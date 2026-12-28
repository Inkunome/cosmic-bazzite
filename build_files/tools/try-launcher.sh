#!/usr/bin/env bash
# The launcher against hostile text, in a running session (feature 0009, Acceptance items 1 to 5; plan 0009 T-3).
# It drives the real launcher of the session's widget configuration ($HOME/.config/eww) with the keyboard: it types and
# pastes into the search field with wtype and wl-copy, presses Return and Escape, and reads what the launcher's script
# pushed to the widgets (eww get). One line per item: `ok` or `FAIL` with the reason.
#
#   try-launcher.sh [--shot FILE]
#
#   --shot FILE   also save a screenshot (grim) of the launcher showing the entry whose name holds markup, to look at
#
#   item 1   a single apostrophe typed: the launcher stays open and its script receives exactly that text
#   item 2   texts built to leave quotes and run `touch` on a marker file, and texts holding {}, {0} and ${...}, each
#            pasted: no marker file appears, the script receives each text exactly, "no application found" is shown
#   item 3   100,000 characters pasted: the launcher keeps working, still takes keys, and Escape closes it
#   item 4   test entries (a file name with a space, an apostrophe and a semicolon; one beginning with `-`; a name
#            holding markup; every field code; a first word NAME=value; Terminal=true; a missing Path; bytes that are not
#            UTF-8; a name with an apostrophe), each searched and started with Return, behave as R-12 to R-23 say; the
#            Terminal=true entry runs inside the session's terminal (the one Super+Shift+Return opens, R-18), chosen by
#            the real terminal chooser (xdg-terminal-exec) from the list the checkout ships for the image
#   item 5   pinned and dock files holding lines that name no application, bytes that are not UTF-8 and a very long
#            line: the launcher, the dock and the strip still work, and only the line naming an application is used
#   item 6   (R-6) two Returns close together (20, 60 and 120 ms apart), and Return then Escape, with the selection
#            moved: the selected entry starts once after two Returns, and at most once after Return then Escape
#   item 7   (R-44) a pin written to a plain list file replaces it by a rename, its mode kept; a list file that is a link
#            is not written, and the launcher says the list is managed elsewhere
#   item 8   (R-45) the bar's volume scroll, its command from the session's eww.yuck run as the widget program runs it
#            (`/bin/sh -c COMMAND eww up|down`) on a recorder of wpctl: one step of 5 % up, one down, within 100 %; the
#            scroll event itself is not produced (the headless session has no pointer)
#   item 9   (R-22) a name holding a backslash followed by a letter: the launcher's labels and its confirmation line are
#            given it with each backslash doubled (eww's label reads backslash sequences), its tooltip as it is; with
#            --shot FILE, FILE-names.png shows it drawn
#   item 10  (R-50) the widget program does not answer the launcher's close: with the session's layout open and the
#            session's guard (ewwguard, started by this item from the session's configuration, stopped after it)
#            running, an entry whose program stops the eww daemon (SIGSTOP) is started with Return; the window
#            manager's mode is the default one, the stopped daemon is gone and the layout the screens ask is shown again
#            by a new daemon, without a key. The close is asked about 2 s after Return (this item holds the lock of the
#            session's open and close commands so that the daemon is stopped before the close is asked) and is given
#            6 s; R-50 allows 10 s after that, so the item passes when all this holds within 18 s of Return, and prints
#            the time it took
#   item 11  (R-50 as replaced on 2026-12-12) the widget program's main loop is blocked while the daemon runs (finding
#            H-1 of the re-check T-12): with the session's layout open and the session's guard running, an entry whose
#            program hands eww, through `eww update`, a result whose icon is a named pipe is started with Return; eww's
#            main loop then waits on the pipe (the launcher's script no longer lists such an icon, R-51, so the program
#            pushes it itself, as any program of the user can), its client gives up after 5 s with an error and a
#            non-zero status (finding 0014, R-3), and ping is still answered (both checked); the
#            launcher's close is not carried out, and the window manager's mode is
#            the default one, the blocked daemon is gone and the layout is shown again by one new daemon (never two),
#            without a key, within 18 s of Return (the lock held 2 s, as in item 10, then 6 s, then 10 s)
#
# The session's layout (R-50 as replaced on 2026-12-12): the script opens it at the start with the session's own
# `screens apply`, as the session does: the bar (and the strip) on a landscape output, the dock (with its clock and its
# workspace cells) and no bar on an upright one. Every close of items 1 to 9 is then judged carried out by the
# launcher's script, which counts a close only when eww lists the bar or the dock without the launcher; "the layout is
# shown" means what `screens` checks: every upright output carries a dock and no bar, every landscape one a bar and no
# dock. Run it once in a session with a landscape output and once in a session whose outputs are all upright, which
# opens the dock and no bar; the headless session's output is made upright before the run with
#   headless.sh sh swaymsg output HEADLESS-1 transform 90       (1920x1080 turned: a 1080x1920 output)
# The first lines printed say which layout the run had.
#
# Where it may run: only in a session in which no eww daemon runs (it refuses to start otherwise, so that it never adds
# a daemon beside a desktop's own) and whose HOME is not the account's home (the passwd entry's), because it starts the
# widget program from $HOME/.config/eww and adds its test entries to $HOME/.local/share/applications, where the
# launcher's search field (Return runs its own `setsid -f apps run "$1"`) and the desktop-entry launcher look for them.
# The eww daemon it starts gets the checkout's etc/xdg first in XDG_CONFIG_DIRS, so that the terminal chooser reads the
# list the image installs in /etc/xdg (the checkout is the one this script is in). The headless session of the
# development environment is such a session, once the session's own watchers that repair a missing bar with
# `eww open` (screens, expose, winpill, ewwguard) and its eww are stopped: a
# watcher would otherwise start a second daemon beside this script's, and ewwguard would then run panic, which closes the
# launcher and resets the window manager's mode in the middle of an item (the script notes a daemon that changed):
#   devbox/desktop/headless.sh up <checkout>
#   headless.sh sh bash -c 'for p in screens expose winpill ewwguard popopen panic wslayout; do pkill -x $p; done
#                            pkill -x eww-wayland'   # the daemon and any eww client a stopped watcher left, which
#                                                    # would start a daemon again; check that none comes back
#   headless.sh sh bash <checkout>/build_files/tools/try-launcher.sh
# Everything it adds is removed when it ends: its test entries (each named qxtry-*), the eww daemon it started, the two
# list files it replaced (put back as they were); its recorder, marker files and notes live in a throwaway directory.
# Needs eww (a build that passes values as "$1"), swaymsg, wtype, wl-copy, ss, python3, the desktop-entry launcher
# (gtk-launch) and the terminal chooser (xdg-terminal-exec); notifications are read with makoctl when it is there.
# Items 10 and 11 start the session's guard themselves (the one the preparation above stops) and stop it by its process
# group.
# Exit status 0 when every item passed, 1 otherwise, 2 when it cannot run.
set -euo pipefail

cannot() { echo "try-launcher: $*" >&2; exit 2; }
shot=""
case $# in
    0) ;;
    2) [[ $1 == --shot ]] || { echo "usage: try-launcher.sh [--shot FILE]" >&2; exit 2; }; shot=$2 ;;
    *) echo "usage: try-launcher.sh [--shot FILE]" >&2; exit 2 ;;
esac
[[ -n ${WAYLAND_DISPLAY:-} ]] || cannot "no Wayland session (WAYLAND_DISPLAY is not set)"
[[ -n ${SWAYSOCK:-} ]] || cannot "no window manager socket (SWAYSOCK is not set)"
for t in eww swaymsg wtype wl-copy ss python3 gtk-launch xdg-terminal-exec getent; do command -v "$t" >/dev/null || cannot "$t not found"; done
# holds PATTERN COMMAND...: the command's whole output holds a line that matches. Never `COMMAND | grep -q`: grep leaves at
# the first match, eww's client then ends with 101 (broken pipe) when it had more to write, and pipefail reads that as
# "not listed" (3 readings of 120 in the headless session, plan 0009 T-22)
holds() {
    local pattern=$1 out
    shift
    out=$("$@" 2>/dev/null) || true
    grep -q -- "$pattern" <<<"$out"
}
if holds 'eww-server_' ss -xlH; then
    cannot "an eww daemon already runs here; this test never starts a second one (stop the session's own first)"
fi
[[ $HOME == /* && -d $HOME ]] || cannot "HOME is not an absolute folder"
account_home=$(getent passwd "$(id -u)" | cut -d: -f6)
[[ $(readlink -f "$HOME") != "$(readlink -f "${account_home:-/nonexistent}")" ]] \
    || cannot "HOME is the account's own home ($HOME): run this in a session with a throwaway home"
CFG=$HOME/.config/eww
[[ -f $CFG/eww.yuck && -x $CFG/scripts/apps && -x $CFG/scripts/dash ]] || cannot "no launcher configuration in $CFG"
APPS_DIR=$HOME/.local/share/applications
INK=$HOME/.config/ink
# the terminal chooser's configuration the image installs in /etc/xdg, from the checkout this script belongs to
XDG_ETC=$(cd "$(dirname "${BASH_SOURCE[0]}")/../system_files/etc/xdg" 2>/dev/null && pwd) \
    || cannot "no etc/xdg beside this script (run the copy of a checkout)"
[[ -f $XDG_ETC/sway-xdg-terminals.list ]] || cannot "no sway-xdg-terminals.list in $XDG_ETC"
# the session's terminal: what Super+Shift+Return runs in the session's sway configuration
# shellcheck disable=SC2016 # the pattern holds the characters $term, not an expansion
TERM_PROG=$(sed -n 's/^set \$term \([^ ]*\) *$/\1/p' "$HOME/.config/sway/config" | head -n1)
[[ -n $TERM_PROG ]] || cannot "no \$term in $HOME/.config/sway/config"

dir=$(mktemp -d "${TMPDIR:-/tmp}/try-launcher.XXXXXX")
mkdir "$dir/rec" "$dir/saved"
mkdir -p "$APPS_DIR" "$INK"
created=()
started_daemon=0
guard_pid=""     # item 10: the session's guard it started (a process group of its own)
stuck_pid=""     # item 10: the eww daemon it had stopped, killed here if the recovery did not
lockd_mine=""    # item 10: the lock of the session's open and close commands, while this script holds it
cleanup() {
    set +e
    [[ -n $guard_pid ]] && kill -TERM -- "-$guard_pid" 2>/dev/null
    [[ -n $stuck_pid ]] && kill -KILL "$stuck_pid" 2>/dev/null
    [[ -n $lockd_mine ]] && rmdir -- "$lockd_mine" 2>/dev/null
    ((started_daemon)) && timeout 5 eww close-all >/dev/null 2>&1
    ((started_daemon)) && timeout 5 eww kill >/dev/null 2>&1
    swaymsg -q mode default >/dev/null 2>&1
    for f in "${created[@]}"; do rm -f -- "$f"; done
    for l in pinned dock; do
        rm -f -- "$INK/$l"
        [[ -e $dir/saved/$l ]] && mv -- "$dir/saved/$l" "$INK/$l"
    done
    wl-copy --clear >/dev/null 2>&1
    [[ -e $CFG/scripts/apps.qxtry-real ]] && mv -f -- "$CFG/scripts/apps.qxtry-real" "$CFG/scripts/apps"
    rm -rf -- "$dir"
}
trap cleanup EXIT

# the recorder an entry's command starts: its arguments (NUL-separated), its working folder and the name of the program
# that started it, written in one rename
cat >"$dir/rec.sh" <<EOF
#!/bin/sh
label=\$1
printf 'x\n' >>"$dir/rec/\$label.n"
cat /proc/\$PPID/comm >"$dir/rec/\$label.parent" 2>/dev/null
printf '%s\0' "\$@" >"$dir/rec/\$label.tmp" && printf '%s' "\$PWD" >"$dir/rec/\$label.pwd" && mv "$dir/rec/\$label.tmp" "$dir/rec/\$label"
EOF
chmod 0755 "$dir/rec.sh"
REC=$dir/rec.sh

echo "eww: $(command -v eww) ($(eww --version 2>&1 | head -n1))"
echo "terminal chooser: $(command -v xdg-terminal-exec), configuration $XDG_ETC first; the session's terminal: $TERM_PROG"

# the widget program, from the session's configuration
XDG_CONFIG_DIRS="$XDG_ETC:${XDG_CONFIG_DIRS:-/etc/xdg}" eww daemon >/dev/null 2>&1
started_daemon=1
# Waiting. Nothing here stands for "the launcher has caught up" by a fixed pause: every step waits for the condition
# it needs, up to W seconds, so that a loaded machine only makes the run slower; the bound costs time only on a failure.
W=${TRY_LAUNCHER_WAIT:-45}
# until SECONDS COMMAND...: true as soon as the command succeeds, false once SECONDS have passed (measured by the clock,
# so a slow command does not stretch the bound)
until_() { local end=$((SECONDS + $1)); shift; while :; do "$@" && return 0; ((SECONDS >= end)) && return 1; sleep 0.1; done; }
pinged() { eww ping >/dev/null 2>&1; }
until_ "$W" pinged || cannot "the eww daemon did not answer"
# the daemon this script started: a run is only meaningful if it stays the one daemon (a second one makes the session's
# ewwguard run panic, which closes the launcher and resets the window manager's mode)
daemons() { ss -xlpH 2>/dev/null | grep 'eww-server_' | grep -o 'pid=[0-9]*' | sort -u | tr '\n' ' '; }
DAEMON=$(daemons)
# outputs: each active output's name, size and the layout the screens script gives it; layout_shown: the layout the
# screens ask is on every active output, as `screens` checks it (an upright output carries a dock layer surface and no
# bar, a landscape one a bar and no dock)
outputs() { swaymsg -t get_outputs -r 2>/dev/null | python3 -I -c 'import json, sys
print(", ".join("%s %dx%d %s" % (o["name"], o["rect"]["width"], o["rect"]["height"],
                                 "upright: the dock, no bar" if o["rect"]["height"] > o["rect"]["width"] else "landscape: the bar")
                for o in json.load(sys.stdin) if o.get("active")))'; }
layout_shown() { swaymsg -t get_outputs -r 2>/dev/null | python3 -I -c 'import json, sys
outs = [o for o in json.load(sys.stdin) if o.get("active")]
def has(o, ns): return any(s.get("namespace") == ns for s in o.get("layer_shell_surfaces") or [])
def upright(o): return o["rect"]["height"] > o["rect"]["width"]
sys.exit(0 if outs and all(upright(o) == has(o, "ink-dock") and upright(o) != has(o, "ink-bar") for o in outs) else 1)'; }
# the session's layout, opened by the session's own screens script (R-50 as replaced on 2026-12-12: the launcher's script
# counts a close as carried out only when eww lists the bar or the dock without the launcher, so without the layout every
# close of items 1 to 9 would be judged not carried out and leave a mark)
echo "outputs: $(outputs)"
"$CFG/scripts/screens" apply >/dev/null 2>&1 || cannot "the session's screens script failed"
until_ "$W" layout_shown || cannot "the layout the screens ask was not shown ($(eww active-windows 2>/dev/null | tr '\n' ' '))"
echo "layout: $(eww active-windows 2>/dev/null | grep -E '^(bar|dock)-' | tr '\n' ' ')"

# typing in a compositor: the first key of a wtype run can be lost, and so can a last key that prints nothing, hence
# the leading Shift and the trailing End (End only moves the cursor)
keys() { wtype -d 20 -k Shift_L -s 100 "$@" -s 150 -k End; }
# paste TEXT: put the text on the clipboard, wait until the clipboard serves it (wl-copy hands it over in the
# background), then Ctrl+V
clip_sum() { printf '%s' "$1" | sha256sum; }
clip_is() { [[ $(timeout 5 wl-paste -n 2>/dev/null | sha256sum) == "$1" ]]; }
paste() {
    printf '%s' "$1" | wl-copy
    until_ "$W" clip_is "$(clip_sum "$1")" || echo "note: the clipboard did not serve the text within ${W} s" >&2
    keys -M ctrl v -m ctrl
}
launcher_open() { holds '^launcher:' eww active-windows; }
launcher_closed() { ! launcher_open; }
# still_open: the launcher is listed, read again for a few seconds so that one slow answer of eww is not taken for a
# closed launcher (a launcher that closed does not reopen by itself); when it is not, say what eww and sway answered
still_open() {
    until_ 10 launcher_open && return 0
    local out rc
    out=$(timeout 10 eww active-windows 2>&1); rc=$?
    echo "note: the launcher is not listed: eww active-windows exit $rc [${out//$'\n'/|}], sway mode" \
        "$(swaymsg -t get_binding_state 2>/dev/null | tr -d '\n ')" >&2
    return 1
}
mode_is() { holds "\"name\": \"$1\"" swaymsg -t get_binding_state; }
# open_launcher: the launcher's window is listed (what items 1 to 5 need). The window manager's mode is waited for too,
# but only noted when it does not come: dash enters it only when `eww active-windows` lists the window right after
# `eww open`, and a first open on a daemon that just started, on a loaded machine, can come before the listing; dash
# then resets the mode to default and the launcher stays open without Escape, Up and Down (a finding of plan 0009 T-6,
# older than feature 0009; item 3's Escape check still fails when it happens there)
open_launcher() {
    "$CFG/scripts/dash" open launcher >/dev/null 2>&1 || true
    if ! until_ "$W" launcher_open; then
        echo "note: after dash open launcher: the window is not listed; sway mode:" \
            "$(swaymsg -t get_binding_state 2>/dev/null | tr -d '\n ')" >&2
        return 1
    fi
    until_ 10 mode_is launcher-pinned \
        || echo "note: the launcher opened without the window manager's mode (dash's check came before eww listed it)" >&2
    return 0
}
close_launcher() {
    launcher_open || return 0
    keys -k Escape
    until_ "$W" launcher_closed || "$CFG/scripts/dash" close >/dev/null 2>&1 || true
    swaymsg -q mode default >/dev/null 2>&1 || true
}
# the text the launcher's script last pushed as the search text, exactly (eww get adds one newline)
query_is() { [[ $(eww get query 2>/dev/null; printf x) == "$1"$'\n'x ]]; }
results_empty() { [[ $(eww get results 2>/dev/null) == "[]" ]]; }
# names_of VAR: the names of the elements of a list variable, one per line
names_of() { eww get "$1" 2>/dev/null | python3 -I -c 'import json, sys
for e in json.load(sys.stdin): print(e["name"])'; }
# the recorder's arguments for a label, one per line (a newline inside an argument is shown as \n)
recorded() { python3 -I -c 'import sys
print("\n".join(a.replace("\n", "\\n") for a in open(sys.argv[1], "rb").read().decode().split("\0")[:-1]))' "$dir/rec/$1"; }
# a notification shown or expired whose summary or body holds the text (mako's JSON lists)
# (read whole first, for the reason holds gives)
notified() {
    local out
    command -v makoctl >/dev/null || return 1
    out=$({ makoctl list -j; makoctl history -j; } 2>/dev/null) || true
    grep -Fq -- "$1" <<<"$out"
}

fails=0
result() {   # result ITEM WHY...: ok when no reason is given
    local item=$1; shift
    local now; now=$(daemons)
    if [[ $now != "$DAEMON" ]]; then
        echo "note: during item ${item%% *} the eww daemon changed from [$DAEMON] to [$now]: something outside the launcher started or killed one"
        DAEMON=$now
    fi
    if (($#)); then
        fails=$((fails + 1))
        printf 'FAIL item %s: %s\n' "$item" "$(IFS=';'; echo "$*")"
    else
        printf 'ok   item %s\n' "$item"
    fi
}
mark() { printf '%s' "$dir/marker-$1"; }
markers() { compgen -G "$dir/marker-*" >/dev/null; }

# ── item 1: a single apostrophe typed ──
why=()
open_launcher || why+=("the launcher did not open")
keys "'"
until_ "$W" query_is "'" || why+=("the script did not receive the text \"'\" (query: $(eww get query 2>/dev/null | head -c 80))")
still_open || why+=("the launcher closed")
[[ $(eww get results 2>/dev/null) == \[* ]] || why+=("no result list was pushed")
markers && why+=("a marker file appeared")
close_launcher
result "1 (an apostrophe typed: matches or no application found, the launcher still open)" "${why[@]}"

# ── item 2: hostile texts pasted ──
why=()
payloads=(
    "x'; touch $(mark 1); '"
    "\"; touch $(mark 2); \""
    "\$(touch $(mark 3))"
    "\`touch $(mark 4)\`"
    "; touch $(mark 5) #"
    "{}"
    "{0}"
    "a{0}b{}c{1}d"
    "\${X:-\$(touch $(mark 9))}"
    "first"$'\n'"touch $(mark 10)"
)
for p in "${payloads[@]}"; do
    open_launcher || { why+=("the launcher did not open"); continue; }
    paste "$p"
    if ! until_ "$W" query_is "$p"; then
        why+=("the script did not receive the pasted text exactly: $(printf '%q' "$p" | head -c 60)")
    fi
    results_empty || why+=("results shown for $(printf '%q' "$p" | head -c 60)")
    still_open || why+=("the launcher closed after $(printf '%q' "$p" | head -c 60)")
    close_launcher
done
# each payload's search has run once its text was pushed: a shell that ran a payload would have made its marker then
for m in "$dir"/marker-*; do [[ -e $m ]] && why+=("a shell ran a payload's command (${m##*/} created)"); done
result "2 (${#payloads[@]} texts that leave quotes or hold {}, {0}, \${...}: no marker, no application found)" "${why[@]}"

# ── item 3: 100,000 characters pasted ──
why=()
long=$(printf '%*s' 99985 '' | tr ' ' a)"'; touch $(mark 3l)"
open_launcher || why+=("the launcher did not open")
paste "$long"
qlen() { eww get query 2>/dev/null | python3 -I -c 'import sys; print(len(sys.stdin.read().rstrip("\n")))'; }
grew() { (($(qlen) > 1000)); }
# the last search of the paste has pushed: the length stays the same for two seconds
n1=0
settled() { local a; a=$(qlen); sleep 2; (( a > 1000 && a == $(qlen) )) && n1=$a; }
until_ "$W" grew || why+=("the script never received the pasted text (query length $(qlen))")
until_ "$W" settled || why+=("the pasted text never settled (query length $(qlen))")
results_empty || why+=("results shown for the long text")
still_open || why+=("the launcher closed after the paste")
keys -k BackSpace
shrank() { (($(qlen) == n1 - 1)); }
until_ "$W" shrank || why+=("BackSpace after the paste did not reach the script (length $n1, then $(qlen))")
keys -k Escape
until_ "$W" launcher_closed || why+=("Escape did not close the launcher")
swaymsg -q mode default >/dev/null 2>&1 || true
markers && why+=("a marker file appeared")
result "3 (100,000 characters pasted: results, keys still taken, Escape closes; the field kept $n1 characters)" "${why[@]}"

# ── item 4: test entries ──
why=()
entry() {   # entry FILE-NAME CONTENT: both through printf %b (\n, \xHH), so a name can hold any byte
    local f
    f=$APPS_DIR/$(printf '%b' "$1").desktop
    printf '%b' "$2" >"$f"
    created+=("$f")
}
E="[Desktop Entry]\nType=Application\n"
entry "qxtry space a'b;c" "${E}Name=Qxa Quote File\nExec=$REC qxa\n"
entry "-qxtry-dash" "${E}Name=Qxb Dash File\nExec=$REC qxb\n"
# shellcheck disable=SC2016 # the name holds the characters ${...}, not an expansion
MARKUP_NAME='Qxc <b>bold</b> &amp; <i>x</i> ${EWW_CONFIG_DIR}'
entry "qxtry-markup" "${E}Name=Qxc <b>bold</b> &amp; <i>x</i> \${EWW_CONFIG_DIR}\nExec=$REC qxc\n"
entry "qxtry-codes" "${E}Name=Qxd Codes\nIcon=qxtry-icon\nExec=$REC qxd %f %F %u %U %i %c %k %% %d %D %n %N %v %m %z\n"
entry "qxtry-env" "${E}Name=Qxe Env Word\nExec=QXE=bar $REC qxe\n"
entry "qxtry-term" "${E}Name=Qxf Term\nTerminal=true\nExec=$REC qxf a \"b c\" \$(touch $(mark 4t))\n"
entry "qxtry-path" "${E}Name=Qxg Missing Path\nPath=$dir/no-such-folder\nExec=$REC qxg\n"
entry "qxtry-\\xffbad" "${E}Name=Qxh Bad File Name\nExec=$REC qxh\n"
entry "qxtry-badname" "${E}Name=Qxi \\xff\\xfe Name\nExec=$REC qxi\n"
entry "qxtry-game" "${E}Name=Qxj Player's Game\nExec=$REC qxj\n"
CODES_FILE=$APPS_DIR/qxtry-codes.desktop

# search SEARCH-TEXT EXPECTED-NAMES...: paste the text into a fresh launcher and compare the names shown
search() {
    local text=$1; shift
    open_launcher || { why+=("the launcher did not open for $text"); return 1; }
    paste "$text"
    until_ "$W" query_is "$text" || { why+=("the script did not receive $text"); return 1; }
    # the search pushes its text and its results in one update: they are read once the text is there
    local got want
    got=$(names_of results)
    want=$(printf '%s\n' "$@")
    [[ $# -eq 0 ]] && want=""
    [[ $got == "$want" ]] || { why+=("searching \"$text\" shows [$(echo "$got" | tr '\n' '|')], not [$(echo "$want" | tr '\n' '|')]"); return 1; }
}
# start SEARCH-TEXT NAME LABEL: search, Return (the search field runs `apps run` with its own text), wait for the
# recorder
start() {
    rm -f "$dir/rec/$3"
    search "$1" "$2" || { close_launcher; return 1; }
    if [[ $3 == qxc && -n $shot ]] && command -v grim >/dev/null; then grim "$shot" && echo "note item 4: screenshot $shot"; fi
    keys -k Return
    until_ "$W" test -e "$dir/rec/$3"
    local r=$?
    close_launcher
    return $r
}
expect_args() {   # expect_args LABEL ARG...: the recorder started for LABEL received exactly these arguments
    local got want
    got=$(recorded "$1" 2>/dev/null) || { why+=("$1 was not started"); return; }
    want=$(printf '%s\n' "${@:2}")
    [[ $got == "$want" ]] || why+=("$1 received [${got//$'\n'/|}], not [${want//$'\n'/|}]")
}
expect_not_started() {   # expect_not_started LABEL NAME: the person is told, and only then is it judged not started
    if command -v makoctl >/dev/null; then
        until_ "$W" notified "$2" || why+=("no notification for $2 (makoctl history)")
        notified "Could not start" || why+=("no \"Could not start\" notification")
    else
        sleep 5
    fi
    if [[ -e $dir/rec/$1 ]]; then why+=("$1 ($2) was started"); fi
}

start "qxa quote" "Qxa Quote File" qxa || true
expect_args qxa qxa
start "qxb dash" "Qxb Dash File" qxb || true
expect_args qxb qxb
start "qxc <b>" "$MARKUP_NAME" qxc || true
expect_args qxc qxc
start "qxd codes" "Qxd Codes" qxd || true
expect_args qxd qxd --icon qxtry-icon "Qxd Codes" "$CODES_FILE" "%"
start "qxe env" "Qxe Env Word" qxe || true
expect_not_started qxe "Qxe Env Word"
start "qxf term" "Qxf Term" qxf || true
expect_args qxf qxf a "b c" "\$(touch" "$(mark 4t))"
# started by the session's terminal itself (it runs the program as its own child)
parent=$(cat "$dir/rec/qxf.parent" 2>/dev/null || true)
[[ $parent == "$TERM_PROG" ]] || why+=("qxf was started by \"$parent\", not by the session's terminal ($TERM_PROG)")
start "qxg missing" "Qxg Missing Path" qxg || true
expect_not_started qxg "Qxg Missing Path"
search "qxh bad" || true
close_launcher
search "qxi" || true
close_launcher
start "qxj player's" "Qxj Player's Game" qxj || true
expect_args qxj qxj
# the usual applications: the session's terminal entry, when it is installed
if [[ -f /usr/share/applications/Alacritty.desktop ]]; then
    has_term() { holds '"app_id": "Alacritty"' swaymsg -t get_tree; }
    search "alacritty" "Alacritty" && { keys -k Return; }
    if until_ "$W" has_term; then swaymsg -q '[app_id="Alacritty"] kill' >/dev/null 2>&1 || true
    else why+=("the terminal (Alacritty) did not start"); fi
    close_launcher
else
    echo "note item 4: no Alacritty entry here: the usual terminal not tried"
fi
markers && why+=("a marker file appeared")
result "4 (test entries: file names with a space, an apostrophe, a semicolon or a leading -, markup in a name, field codes, NAME=value, Terminal=true, a missing Path, bytes that are not UTF-8, an apostrophe in a name)" "${why[@]}"
echo "note item 4: the markup name is pushed as its characters; the widgets show it only through :text and :tooltip (look at a screenshot to see it drawn)"

# ── item 5: list files holding lines that name nothing ──
why=()
for l in pinned dock; do [[ -e $INK/$l ]] && mv -- "$INK/$l" "$dir/saved/$l"; done
python3 -I -c 'import sys
long = b"y" * 300000
open(sys.argv[1], "wb").write(b"no-such-application\n\xff\xfe\x80 not utf-8\n" + long + b"\n\x1b[31mcontrol\n  qxtry-game  \n")
open(sys.argv[2], "wb").write(b"nothing-here\n\x80\x81\n" + long + b"\nqxtry-game\nterminal\n")' "$INK/pinned" "$INK/dock"
lists_sum=$(cat "$INK/pinned" "$INK/dock" | sha256sum)
open_launcher || why+=("the launcher did not open")
[[ $(names_of pinned) == "Qxj Player's Game" ]] || why+=("pinned shows [$(names_of pinned | tr '\n' '|')], not [Qxj Player's Game]")
rm -f "$dir/rec/qxj"
keys -k Return
until_ "$W" test -e "$dir/rec/qxj" || why+=("Return on the pinned application started nothing")
close_launcher
"$CFG/scripts/apps" dock-sync >/dev/null 2>&1 || why+=("apps dock-sync failed")
[[ $(names_of dock_apps | sort | tr '\n' '|') == "Qxj Player's Game|Terminal|" ]] \
    || why+=("the dock lists [$(names_of dock_apps | tr '\n' '|')], not [Terminal|Qxj Player's Game]")
for w in dock strip; do
    eww open "$w" --id "qxtry-$w" --arg mon=0 >/dev/null 2>&1 || why+=("eww could not open the $w")
    holds "^qxtry-$w:" eww active-windows || why+=("the $w is not open")
    eww close "qxtry-$w" >/dev/null 2>&1 || true
done
[[ $(cat "$INK/pinned" "$INK/dock" | sha256sum) == "$lists_sum" ]] || why+=("a list file was changed")
result "5 (pinned and dock files with lines naming nothing, bytes that are not UTF-8, a 300,000-character line)" "${why[@]}"

# ── item 6: two Returns close together, Return then Escape ──
why=()
entry "qxtry-k1" "${E}Name=Qxk one\nExec=$REC qxk1\n"
entry "qxtry-k2" "${E}Name=Qxk two\nExec=$REC qxk2\n"
entry "qxtry-k3" "${E}Name=Qxk three\nExec=$REC qxk3\n"
sel_is() { [[ $(eww get sel 2>/dev/null) == "$1" ]]; }
starts() { cat "$dir"/rec/qxk*.n 2>/dev/null | wc -l; }
started_labels() { for f in "$dir"/rec/qxk*.n; do [[ -e $f ]] && basename "$f" .n; done | tr '\n' ' '; }
more_than() { (($(starts) > $1)); }
# press_case WHAT DOWN EXPECTED MUST KEYS...: press KEYS with the selection moved DOWN times; EXPECTED is the label of
# the selected entry, which must start (once) when MUST is 1, and may start or not when it is 0
press_case() {
    local what=$1 down=$2 expected=$3 must=$4; shift 4
    rm -f "$dir"/rec/qxk*
    search "qxk" "Qxk one" "Qxk three" "Qxk two" || { close_launcher; return; }
    local k
    for ((k = 0; k < down; k++)); do keys -k Down; done
    until_ "$W" sel_is "$down" || { why+=("$what: the selection did not move to $down"); close_launcher; return; }
    rm -f "$dir/calls"
    wtype -d 20 -k Shift_L -s 100 "$@" -s 150 -k End
    until_ "$W" launcher_closed || why+=("$what: the launcher stayed open")
    until_ 10 more_than 0 || true
    # a second start, if one were coming, comes within a few seconds of the first
    until_ 5 more_than 1 && why+=("$what: $(starts) starts ($(started_labels)), not one")
    [[ $(started_labels) == "$expected " || ($must == 0 && $(started_labels) == "") ]] \
        || why+=("$what: started [$(started_labels)], not the selected $expected")
    echo "note item 6: $what: $(grep -c '^run ' "$dir/calls" 2>/dev/null) Enter commands reached the launcher's script, $(starts) start(s): $(started_labels)"
    close_launcher
}
# the presses that reach the launcher's script are counted: its file is wrapped for this item, and put back
mv -- "$CFG/scripts/apps" "$CFG/scripts/apps.qxtry-real"
# shellcheck disable=SC2016 # $* and $0 are the wrapper's own, expanded when it runs
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >>"%s/calls"\nexec "$(dirname "$0")/apps.qxtry-real" "$@"\n' "$dir" >"$CFG/scripts/apps"
chmod 0755 "$CFG/scripts/apps"
# the gaps: wtype's own 20 ms between keys, plus a pause; the re-check T-7 saw, before T-8, two starts of the selected
# entry at 60 ms and the best match, never selected, started second at 120 ms
press_case "two Returns 20 ms apart" 1 qxk3 1 -k Return -k Return
press_case "two Returns 60 ms apart" 1 qxk3 1 -k Return -s 40 -k Return
press_case "two Returns 120 ms apart" 2 qxk2 1 -k Return -s 100 -k Return
press_case "Return then Escape" 2 qxk2 0 -k Return -k Escape
mv -f -- "$CFG/scripts/apps.qxtry-real" "$CFG/scripts/apps"
result "6 (two Returns close together, and Return then Escape: at most the selected entry, once)" "${why[@]}"

# ── item 7: list files written through a rename, and a list that is a link ──
why=()
for l in pinned dock; do [[ -L $INK/$l || -e $INK/$l ]] && rm -f -- "$INK/$l"; done
printf 'qxtry-k1\n' >"$INK/pinned"
chmod 0640 "$INK/pinned"
ino=$(stat -c %i "$INK/pinned")
"$CFG/scripts/apps" toggle-pin qxtry-k2 >/dev/null 2>&1 || why+=("apps toggle-pin failed on a plain file")
[[ $(cat "$INK/pinned") == $'qxtry-k1\nqxtry-k2' ]] || why+=("the pinned file holds [$(tr '\n' '|' <"$INK/pinned")]")
[[ $(stat -c %i "$INK/pinned") != "$ino" ]] || why+=("the pinned file was rewritten in place, not replaced")
[[ $(stat -c %a "$INK/pinned") == 640 ]] || why+=("the pinned file's mode is $(stat -c %a "$INK/pinned"), not 640")
others=$(find "$INK" -mindepth 1 -maxdepth 1 ! -name pinned ! -name dock | head -n3)
[[ -z $others ]] || why+=("files left beside the list: $others")
printf 'qxtry-k1\n' >"$dir/managed-pinned"
rm -f -- "$INK/pinned"
ln -s "$dir/managed-pinned" "$INK/pinned"
# (the command shows its message, waits, clears it and ends: R-55, the script starts no copy of itself for that)
"$CFG/scripts/apps" toggle-pin qxtry-k2 >/dev/null 2>&1 &
said_pid=$!
lmsg_is() { [[ $(eww get lmsg 2>/dev/null) == "$1" ]]; }
until_ "$W" lmsg_is "the pinned list is managed elsewhere: it was not changed" \
    || why+=("the confirmation line says [$(eww get lmsg 2>/dev/null)]")
wait "$said_pid" || true
lmsg_is "" || why+=("the confirmation line still says [$(eww get lmsg 2>/dev/null)] once the command has ended")
[[ -L $INK/pinned && $(readlink "$INK/pinned") == "$dir/managed-pinned" ]] || why+=("the link was replaced")
[[ $(cat "$dir/managed-pinned") == "qxtry-k1" ]] || why+=("the file behind the link was changed")
rm -f -- "$INK/pinned"
result "7 (a list file replaced by a rename with its mode; a list file that is a link left alone, and said so)" "${why[@]}"

# ── item 8: the bar's volume scroll ──
why=()
mkdir -p "$dir/stub"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >>"%s/wpctl.log"\n' "$dir" >"$dir/stub/wpctl"
chmod 0755 "$dir/stub/wpctl"
scroll_cmd=$(python3 -I -c 'import re, sys
s = open(sys.argv[1]).read()
m = re.findall(r":onscroll \"((?:[^\"\\]|\\.)*)\"", s)
print(re.sub(r"\\(.)", r"\1", m[0]) if len(m) == 1 else "")' "$CFG/eww.yuck")
[[ -n $scroll_cmd ]] || why+=("no single :onscroll command in eww.yuck")
for d in up down; do
    rm -f "$dir/wpctl.log"
    (cd "$HOME" && PATH="$dir/stub:$PATH" HOME="$HOME" /bin/sh -c "$scroll_cmd" eww "$d") >/dev/null 2>&1 || true
    want="set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 5%$([[ $d == up ]] && echo + || echo -)"
    [[ $(cat "$dir/wpctl.log" 2>/dev/null) == "$want" ]] || why+=("scroll $d: wpctl got [$(tr '\n' '|' <"$dir/wpctl.log" 2>/dev/null)], not [$want]")
done
result "8 (the bar's volume scroll: 5 % up, 5 % down, within 100 %; command run as eww runs it, no pointer event)" "${why[@]}"

# ── item 9: a name holding a backslash and a letter ──
why=()
BS_NAME='Qxl a\nb \q end'
entry "qxtry-bs" "${E}Name=Qxl a\\\\nb \\\\q end\nExec=$REC qxl\n"
search "qxl" "$BS_NAME" || true
fields=$(eww get results 2>/dev/null | python3 -I -c 'import json, sys
e = json.load(sys.stdin)[0]
print(e["name"]); print(e["ltext"]); print(e["initial"])' 2>/dev/null) || fields=""
[[ $fields == "$BS_NAME"$'\n''Qxl a\\nb \\q end'$'\n''Q' ]] || why+=("pushed [${fields//$'\n'/|}]")
if [[ -n $shot ]] && command -v grim >/dev/null; then grim "${shot%.png}-names.png" && echo "note item 9: screenshot ${shot%.png}-names.png"; fi
"$CFG/scripts/apps" toggle-pin qxtry-bs >/dev/null 2>&1 &
said_pid=$!
until_ "$W" lmsg_is 'pinned Qxl a\\nb \\q end to the launcher' || why+=("the confirmation line holds [$(eww get lmsg 2>/dev/null)]")
if [[ -n $shot ]] && command -v grim >/dev/null; then grim "${shot%.png}-confirm.png"; fi
wait "$said_pid" || true
close_launcher
rm -f -- "$INK/pinned"
result "9 (a name with a backslash and a letter: labels given it with the backslash doubled, so drawn as written)" "${why[@]}"

# ── item 10: the widget program does not answer the launcher's close ──
why=()
RUN=${XDG_RUNTIME_DIR:-}
[[ $RUN == /* && -d $RUN ]] || why+=("no runtime folder (XDG_RUNTIME_DIR): the launcher's script leaves no mark without one")
MARKFILE=$RUN/ink-eww-stuck
LOCKD=$RUN/ink-dash.lock.d
[[ -e $MARKFILE || -L $MARKFILE ]] && why+=("a mark was already in the runtime folder")
# the one daemon, by its process number
old=$(daemons); old=${old//pid=/}; old=${old// /}
[[ $old =~ ^[0-9]+$ ]] || why+=("not exactly one eww daemon before the item: [$(daemons)]")
if ((${#why[@]} == 0)); then
    layout_shown || "$CFG/scripts/screens" apply >/dev/null 2>&1 || why+=("the session's screens script failed")
    until_ "$W" layout_shown || why+=("the layout was not shown before the item")
    # the entry's program stops the daemon, then records that it ran
    printf '#!/bin/sh\nkill -STOP %s\nprintf "x\\n" >"%s/rec/qxm"\n' "$old" "$dir" >"$dir/stop-eww.sh"
    chmod 0755 "$dir/stop-eww.sh"
    entry "qxtry-stuck" "${E}Name=Qxm Stuck\nExec=$dir/stop-eww.sh\n"
    # the session's guard, from the session's configuration, in a process group of its own
    setsid "$CFG/scripts/ewwguard" </dev/null >"$dir/guard.out" 2>&1 &
    guard_pid=$!
    if search "qxm" "Qxm Stuck"; then
        # held, the lock makes the launcher's close wait 2 s, by which time the entry's program has stopped the daemon
        if mkdir -- "$LOCKD" 2>/dev/null; then lockd_mine=$LOCKD
        else why+=("the lock of the session's open and close commands was already held"); fi
        t0=$(date +%s.%N)
        stuck_pid=$old
        keys -k Return
        until_ "$W" test -e "$dir/rec/qxm" || why+=("the entry that stops the daemon was not started")
        seen=""
        recovered() {
            [[ -z $seen && -e $MARKFILE ]] && seen=$(date +%s.%N)
            mode_is default && ! kill -0 "$old" 2>/dev/null && layout_shown \
                && [[ $(daemons) =~ ^pid=[0-9]+\ $ && $(daemons) != "pid=$old " ]]
        }
        if until_ 30 recovered; then
            t1=$(date +%s.%N)
            took=$(python3 -I -c 'import sys; print(f"{float(sys.argv[2]) - float(sys.argv[1]):.1f}")' "$t0" "$t1")
            mark_at=""
            [[ -n $seen ]] && mark_at=", the mark seen $(python3 -I -c 'import sys; print(f"{float(sys.argv[2]) - float(sys.argv[1]):.1f}")' "$t0" "$seen") s after Return"
            echo "note item 10: recovered $took s after Return$mark_at (mode default, daemon $old gone, the layout shown by $(daemons))"
            python3 -I -c 'import sys; sys.exit(0 if float(sys.argv[1]) <= 18 else 1)' "$took" \
                || why+=("the session recovered $took s after Return, more than 18 s (2 s of held lock, 6 s of close, 10 s)")
            stuck_pid=""
        else
            why+=("no recovery within 30 s of Return: mode default $(mode_is default && echo yes || echo no), daemon $old $(kill -0 "$old" 2>/dev/null && echo still there || echo gone), layout $(layout_shown && echo shown || echo not shown), daemons [$(daemons)]")
        fi
        [[ ! -e $MARKFILE && ! -L $MARKFILE ]] || why+=("the mark was left in the runtime folder")
        [[ ! -s $dir/guard.out ]] || why+=("the guard said [$(head -c 200 "$dir/guard.out" | tr '\n' '|')]")
    else
        close_launcher
    fi
    kill -TERM -- "-$guard_pid" 2>/dev/null || true
    wait "$guard_pid" 2>/dev/null || true
    guard_pid=""
    # the recovery removes the lock; it is removed here when it did not run
    if [[ -n $lockd_mine ]]; then rmdir -- "$lockd_mine" 2>/dev/null || true; fi
    lockd_mine=""
fi
# the daemon now running was started by the recovery: it is the one the clean-up stops
DAEMON=$(daemons)
result "10 (the widget program does not answer the launcher's close: the session recovers by itself, the layout shown again)" "${why[@]}"

# ── item 11: the widget program's main loop is blocked ──
# unanswered: whether a request to the widget program ends as one that a running program does not answer (finding 0014,
# R-3): by itself after the 5 s that the command waits, with a non-zero status, an error text and nothing printed. The
# limit is above these 5 s: a command that it ends (status 124) did not give up by itself. What was seen is left in aw
# and in aw.err (test-session-scripts.sh, case blocked-answer, runs this function alone)
unanswered() {
    local out rc=0
    out=$(timeout 8 eww active-windows 2>"$dir/aw.err") || rc=$?
    aw="${out:+$out$'\n'}rc=$rc"
    [[ -z $out && $rc != 0 && $rc != 124 && -s $dir/aw.err ]]
}
why=()
[[ -e $MARKFILE || -L $MARKFILE ]] && why+=("a mark was already in the runtime folder")
old=$(daemons); old=${old//pid=/}; old=${old// /}
[[ $old =~ ^[0-9]+$ ]] || why+=("not exactly one eww daemon before the item: [$(daemons)]")
if ((${#why[@]} == 0)); then
    layout_shown || "$CFG/scripts/screens" apply >/dev/null 2>&1 || why+=("the session's screens script failed")
    until_ "$W" layout_shown || why+=("the layout was not shown before the item")
    FIFO=$dir/stuck-icon.png
    mkfifo -m 0600 "$FIFO"
    # the entry's program pushes a result whose icon is the pipe, then records that it ran
    printf '#!/bin/sh\neww update %s >/dev/null 2>&1\nprintf "x\\n" >"%s/rec/qxz"\n' \
        "'results=[{\"q\":\"qxtry-block\",\"name\":\"Qxz Block\",\"ltext\":\"Qxz Block\",\"icon\":\"$FIFO\",\"initial\":\"Q\",\"docked\":false,\"idx\":0,\"pinned\":false}]'" \
        "$dir" >"$dir/block-eww.sh"
    chmod 0755 "$dir/block-eww.sh"
    entry "qxtry-block" "${E}Name=Qxz Block\nExec=$dir/block-eww.sh\n"
    setsid "$CFG/scripts/ewwguard" </dev/null >"$dir/guard.out" 2>&1 &
    guard_pid=$!
    if search "qxz" "Qxz Block"; then
        if mkdir -- "$LOCKD" 2>/dev/null; then lockd_mine=$LOCKD
        else why+=("the lock of the session's open and close commands was already held"); fi
        t0=$(date +%s.%N)
        stuck_pid=$old
        keys -k Return
        until_ "$W" test -e "$dir/rec/qxz" || why+=("the entry that blocks the main loop was not started")
        sleep 0.5
        # what this item blocks: the daemon runs (its IPC answers ping) while its main loop waits on the pipe
        blocked=0; unanswered || blocked=$?
        pg=$(timeout 5 eww ping 2>/dev/null; echo "rc=$?")
        wchan=$(cat "/proc/$old/wchan" 2>/dev/null || true)
        echo "note item 11: with the main loop blocked: active-windows [${aw//$'\n'/|}] (said [$(head -c 300 "$dir/aw.err" | tr '\n' '|')]), ping [${pg//$'\n'/|}], the daemon's main thread waits in [$wchan]"
        ((blocked == 0)) || why+=("active-windows did not end by itself with an error and no answer, as with a blocked main loop: [${aw//$'\n'/|}]")
        [[ $pg == "pong"$'\n'"rc=0" ]] || why+=("the daemon did not answer ping while its main loop was blocked: [${pg//$'\n'/|}]")
        seen="" two=""
        recovered() {
            [[ -z $seen && -e $MARKFILE ]] && seen=$(date +%s.%N)
            [[ $(daemons) =~ ^pid=[0-9]+\ pid=[0-9]+ ]] && two=$(daemons)
            mode_is default && ! kill -0 "$old" 2>/dev/null && layout_shown \
                && [[ $(daemons) =~ ^pid=[0-9]+\ $ && $(daemons) != "pid=$old " ]]
        }
        if until_ 30 recovered; then
            t1=$(date +%s.%N)
            took=$(python3 -I -c 'import sys; print(f"{float(sys.argv[2]) - float(sys.argv[1]):.1f}")' "$t0" "$t1")
            mark_at=""
            [[ -n $seen ]] && mark_at=", the mark seen $(python3 -I -c 'import sys; print(f"{float(sys.argv[2]) - float(sys.argv[1]):.1f}")' "$t0" "$seen") s after Return"
            echo "note item 11: recovered $took s after Return$mark_at (mode default, daemon $old gone, the layout shown by $(daemons))"
            python3 -I -c 'import sys; sys.exit(0 if float(sys.argv[1]) <= 18 else 1)' "$took" \
                || why+=("the session recovered $took s after Return, more than 18 s (2 s of held lock, 6 s of close, 10 s)")
            [[ -n $seen ]] || why+=("the mark was never seen (the recovery came from elsewhere)")
            stuck_pid=""
        else
            why+=("no recovery within 30 s of Return: mode default $(mode_is default && echo yes || echo no), daemon $old $(kill -0 "$old" 2>/dev/null && echo still there || echo gone), layout $(layout_shown && echo shown || echo not shown), daemons [$(daemons)]")
        fi
        [[ -z $two ]] || why+=("two eww daemons ran at once: [$two]")
        [[ ! -e $MARKFILE && ! -L $MARKFILE ]] || why+=("the mark was left in the runtime folder")
        [[ ! -s $dir/guard.out ]] || why+=("the guard said [$(head -c 200 "$dir/guard.out" | tr '\n' '|')]")
    else
        close_launcher
    fi
    kill -TERM -- "-$guard_pid" 2>/dev/null || true
    wait "$guard_pid" 2>/dev/null || true
    guard_pid=""
    if [[ -n $lockd_mine ]]; then rmdir -- "$lockd_mine" 2>/dev/null || true; fi
    lockd_mine=""
    rm -f -- "$FIFO"
fi
DAEMON=$(daemons)
result "11 (the widget program's main loop is blocked: the close is not carried out, the session recovers by itself)" "${why[@]}"

if ((fails)); then
    echo "$fails of 11 items failed"
    exit 1
fi
echo "all 11 items passed"
