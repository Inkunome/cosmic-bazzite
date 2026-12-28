#!/usr/bin/env bash
# Tests of small behaviours of the session's scripts, each run with stand-ins for the programs it calls (no window
# manager, no widget program, no desktop): every stand-in is a recorder on a search path of its own, in a temporary
# directory, so nothing outside that directory is read, changed or signalled.
#
#   bash build_files/tools/test-session-scripts.sh      prints one line per assertion, exits 1 when any fails
#
# Cases:
#   scratch-initial   (feature 0009 R-47) the initial of a minimised window is the first character of its application
#                     identifier (or of its class, for a window that has only a class), in upper case, or `?` when it
#                     has neither; the title never decides. The dock draws it through a label's :text, which reads
#                     backslash sequences and no markup: ink-scratch writes each backslash of it twice and leaves any
#                     other character as it is
#   strip-title       (feature 0009 R-49) the strip of minimised windows draws each window's initial and title through
#                     one label's :text: ink-scratch gives that text (`strip`) whole, each backslash written twice;
#                     the label's :limit-width 24 shortens it as drawn (GTK's ellipsis in eww 0.6.0, after the label
#                     has read the backslash sequences), so no cut falls inside an escape; the tooltip's name unchanged
#   winpill-negative  (feature 0009 R-46 as replaced on 2026-12-11) the title-bar buttons are placed for a window on a
#                     screen left of or above the origin, whose coordinates are negative, as for one at a positive
#                     place; a size from the window manager's output stays digits only
#   guard-mark        (feature 0009 R-50, plan 0009 T-13) the guard runs the recovery once for a mark left by the launcher
#                     (an empty regular file of the session's user), removing it first; it ignores and reports a mark
#                     that is a link, a folder or a file of another user (seen through a bind mount in a user
#                     namespace); it never starts a recovery while one runs; its check of two daemons still works; it
#                     never opens the mark (plan 0009 T-15, the mutation survivor G6 of the re-check T-12: opens of the
#                     runtime folder's files are watched with inotify while the guard acts on a mark)
#                     (GUARD=<file> runs the case with another copy of the guard)
#   panic-keeps-its-watcher  (feature 0009 R-52) a recovery started by the session's watcher stops neither the watcher nor
#                     itself, whether the watcher's parent is the first process (started with `setsid -f`, as the
#                     re-check T-12 played it) or another process, still stops an orphaned script of eww, removes the
#                     lock of the session's commands and shows the bar again (`screens apply`); since plan 0009 T-19
#                     (finding L-b of the re-check T-16) also with the watcher an orphan and the recovery started by
#                     another process (the watcher kept by its name), and with the recovery at the end of a chain that
#                     an orphaned shell of eww began (`sh -c` -> `dash toggle` -> `dash close` -> `exec panic`: every
#                     ancestor kept, the toggle and the shell go on after it); run in a process namespace of its own,
#                     so that the recovery lists and signals only the processes of the case (PANIC=<file> runs the
#                     case with another copy of the recovery, to see it fail on the old one); since plan 0009 T-22 also
#                     with the watcher the child of an orphaned script of eww, which is stopped without it
#   dash-lock-removal (finding L-3 of the re-check T-12) `dash close` removes a lock of the session's commands left over
#                     for more than 45 s only while holding the flock of ink-dash.lock.reap in the runtime folder, as
#                     the launcher's script does: while the test holds it the left-over lock stays; once free, it is
#                     removed (DASH=<file> runs the case with another copy of dash)
#   dash-writable-reap (plan 0009 T-22, finding L-3 of the re-check T-20) `dash open launcher` with a left-over lock and
#                     an ink-dash.lock.reap that its group or others may write to (left by an earlier version): the
#                     file is created again, private, the lock removed and the launcher opened; a link, a folder, a
#                     pipe, a file in use and a file of another user stay as they are (DASH=<file> as above)
#                     since plan 0009 T-24 (the mutation survivors of the re-check T-23): a private removal file is kept, a
#                     file put in the place of the one opened is kept, and the other user's file is one that others may
#                     write to
#   late-answer       (finding 0014) every opening of dash, screens, winpill, popopen and wslayout carries --no-daemonize,
#                     and after an opening whose answer was late `dash` looks for the window for up to 3 s; a close
#                     answered after 4 s runs no recovery, a close that does not end runs it (DASH=<file> runs the case
#                     with another copy of dash)
#   launch-applications (feature 0009 R-57, plan 0009 T-24) `launch` ends at once and leaves each application running in a
#                     session of its own, outside its caller's process group; the browser falls back to its Flatpak; the
#                     settings are given the desktop's name they need (LAUNCH=<file> runs the case with another copy)
#   rt-open-restores  (plan 0009 T-22, finding L-4 of the re-check T-20) rt_open goes back to the folder it was called in
#                     and keeps the mask, whether it opened the file or not
#   dash-lock-runtime (feature 0009 R-53) `dash` creates the lock of the session's commands only in the runtime folder,
#                     entered without following a link, owned by the user and writable by nobody else: with no runtime
#                     folder, an empty or a relative one, a link (also written with a trailing slash), a folder others
#                     can write, /tmp (another user's, writable by all) and a folder of another user, `dash close` and
#                     `dash open launcher` each still do their work, and no lock (nor the file of its removal) is
#                     created anywhere: creations in /tmp and in every folder named are watched with inotify while
#                     each runs; with the user's own folder (also written with a trailing slash) the lock is held
#                     while the close is asked and released after (DASH=<file> runs the case with another copy of dash)
#   runtime-helper-copies  (feature 0009 R-54, plan 0009 T-21) every script of the session that keeps a file in the
#                     runtime folder carries the same text of its helpers as dash, and changes none outside it
#   runtime-files     (feature 0009 R-54, plan 0009 T-21) each file the session's commands keep to coordinate (the
#                     screens' lock, signature and monitor map, the window pill's locks and last place, the guards'
#                     locks and the launcher's mark, the flyouts' ticket, caffeine's state, the pointer position, the
#                     lock the recovery removes) is created, written and removed only in the runtime folder, private;
#                     with no usable runtime folder each command still does its work and touches no such file anywhere
#                     (RT_SCRIPTS=<folder> RT_GAMEGUARD=<file> run it with other copies of the scripts)
#   recovery-upright  (feature 0009 R-50 as replaced on 2026-12-12) the recovery shows again the layout the screens ask,
#                     the real recovery (panic) running the real screens script on stand-ins of the window manager
#                     and of a widget program that keeps its open windows: the dock and no bar on a session whose
#                     screens are all upright, the bar on a landscape one, both on one of each; after it, a close of
#                     the launcher by the launcher's script (its own functions, on the same stand-in) is carried out and
#                     leaves no mark, so no second recovery follows; run in a process namespace of its own, like
#                     panic-keeps-its-watcher (APPS=<file> runs the close with another copy of the launcher's script)
#   winpill-cleanup   (feature 0009 R-48) the title-bar buttons' watcher signals the children of a process only when the
#                     number it holds is ASCII digits and greater than zero: its cleanup function, taken from the script,
#                     is run with each kind of value, as the number of the event loop and as that of the poll loop; and
#                     the watcher itself, ended before and after its event loop
#                     started (an empty value once became `pkill -P 0`, every process whose parent is 0)
#   game-quiet        (feature 0017 R-27, R-28) while the game mode's mark (the regular file ink-game-mode.quiet of
#                     the runtime folder) is there, the title buttons are taken away once and no position is looked
#                     up, and the watcher of the thumbnails takes none; both work again within 3 s of its removal,
#                     with no event of the window manager
#   blocked-answer    (finding 0014, R-3) what item 11 of try-launcher.sh takes for a widget program that does not
#                     answer: the command's own error after its 5 s; not an answer, an empty success or a command that
#                     does not end (TRY=<file> runs the case with another copy of try-launcher.sh)
#   poll-limits       (finding 0016) a poll of the bar (qs, notifs, audio) ends although a program that it asks never
#                     answers, or ignores the signal that asks it to end: it prints Bluetooth as off, the rest as told,
#                     and leaves no process behind (RT_SCRIPTS=<folder> runs the case with other copies of the scripts)
#   quiet-openings    (feature 0017 R-27) in a game each opening of a panel or of the bars is followed by a writing of
#                     `game`, which stops the polls that it started, after the release of dash's lock; none out of a
#                     game; undone when the game ends meanwhile, also by a script that is stopped at that moment
#                     (RT_SCRIPTS=<folder> as above)
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(cd "$here/../.." && pwd)
SCRATCH="$root/build_files/system_files/usr/bin/ink-scratch"
WINPILL="$root/build_files/system_files/etc/skel/.config/eww/scripts/winpill"
GUARD=${GUARD:-$root/build_files/system_files/etc/skel/.config/eww/scripts/ewwguard}
PANIC=${PANIC:-$root/build_files/system_files/etc/skel/.config/eww/scripts/panic}
DASH=${DASH:-$root/build_files/system_files/etc/skel/.config/eww/scripts/dash}
SCREENS="$root/build_files/system_files/etc/skel/.config/eww/scripts/screens"
EXPOSE="$root/build_files/system_files/etc/skel/.config/eww/scripts/expose"
LAUNCH=${LAUNCH:-$root/build_files/system_files/etc/skel/.config/eww/scripts/launch}
APPS=${APPS:-$root/build_files/system_files/etc/skel/.config/eww/scripts/apps}
RT_SCRIPTS=${RT_SCRIPTS:-$root/build_files/system_files/etc/skel/.config/eww/scripts}
RT_GAMEGUARD=${RT_GAMEGUARD:-$root/build_files/system_files/usr/bin/ink-gameguard}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
failures=0

ok() { printf '  ok: %s\n' "$1"; }
no() { printf '  FAIL: %s\n' "$1"; failures=$((failures + 1)); }
case_() { printf '\ncase %s\n' "$1"; }

command -v jq >/dev/null || { echo "FAIL: jq not found (ink-scratch relies on it)" >&2; exit 1; }

case_ scratch-initial
bin="$tmp/scratch-bin"
mkdir -p "$bin"
# the window manager's tree: minimised windows whose application identifiers begin with a backslash before a letter,
# with <, with &, with a lower-case letter; one with only a class; one with no identifier and no class; one with an
# empty identifier; their titles begin otherwise, so that an initial taken from a title is told apart
cat >"$bin/swaymsg" <<'EOF'
#!/bin/sh
[ "$1 $2" = "-t get_tree" ] || exit 1
cat <<'TREE'
{"nodes":[{"name":"__i3","nodes":[{"name":"__i3_scratch","floating_nodes":[
 {"id":11,"name":"one","app_id":"\\nfoo"},
 {"id":12,"name":"two","app_id":"<b>app"},
 {"id":13,"name":"three","app_id":"&amp;app"},
 {"id":14,"name":"\\four","app_id":"zed"},
 {"id":15,"name":"five","app_id":null,"window_properties":{"class":"beta"}},
 {"id":16,"name":"six","app_id":null},
 {"id":17,"name":"seven","app_id":""}]}]}]}
TREE
EOF
chmod 0755 "$bin/swaymsg"
if out=$(PATH="$bin:/usr/bin:/bin" bash "$SCRATCH" list); then
    want='["\\\\","<","&","Z","B","?","?"]'
    got=$(jq -c '[.[].initial]' <<<"$out")
    if [[ $got == "$want" ]]; then
        ok "each initial is the identifier's first character in upper case, or ?, a backslash written twice ($got)"
    else
        no "the initials are $got, not $want"
    fi
    got=$(jq -c '[.[].id]' <<<"$out")
    if [[ $got == '[11,12,13,14,15,16,17]' ]]; then ok "every window listed"; else no "the windows listed are $got"; fi
else
    no "ink-scratch list failed"
fi
# the first character by Unicode's rules, whatever the locale of the session: an accented letter, a letter whose upper
# case is two characters, Greek, Cyrillic, characters with no upper case (CJK, an emoji), a digit, markup characters, a
# backslash, an empty identifier, a first byte that is not UTF-8 (written with printf, as raw bytes) and a valid first
# character after an invalid byte; the title begins with another letter
bin="$tmp/unicode-bin"
mkdir -p "$bin"
cat >"$bin/swaymsg" <<'EOF'
#!/bin/sh
[ "$1 $2" = "-t get_tree" ] || exit 1
printf '%s' '{"nodes":[{"name":"__i3","nodes":[{"name":"__i3_scratch","floating_nodes":['
printf '%s' '{"id":31,"name":"t","app_id":"éclair"},{"id":32,"name":"t","app_id":"ßharp"},'
printf '%s' '{"id":33,"name":"t","app_id":"λmbda"},{"id":34,"name":"t","app_id":"дom"},'
printf '%s' '{"id":35,"name":"t","app_id":"日本"},{"id":36,"name":"t","app_id":"😀face"},'
printf '%s' '{"id":37,"name":"t","app_id":"7zip"},{"id":38,"name":"t","app_id":"<b>"},'
printf '%s' '{"id":39,"name":"t","app_id":"&lt;"},{"id":40,"name":"t","app_id":"\\x"},'
printf '%s' '{"id":41,"name":"t","app_id":""},{"id":42,"name":"t","app_id":"'
printf '\377\376abc'
printf '%s' '"},{"id":43,"name":"t","app_id":"'
printf 'abc\377'
printf '%s' '"},{"id":44,"name":"t","app_id":"ıx"}]}]}]}'
EOF
chmod 0755 "$bin/swaymsg"
want_i='["É","SS","Λ","Д","日","😀","7","<","&","\\\\","?","?","A","I"]'
want_s='["É","S","Λ","Д","日","😀","7","<","&","\\","?","?","A","I"]'
want_i=$(jq -c . <<<"$want_i")
want_s=$(jq -c . <<<"$want_s")
for loc in C fr_FR.UTF-8 en_US.UTF-8; do
    if out=$(LC_ALL=$loc PATH="$bin:/usr/bin:/bin" bash "$SCRATCH" list); then
        got=$(jq -c '[.[].initial]' <<<"$out")
        if [[ $got == "$want_i" ]]; then
            ok "LC_ALL=$loc: the initials are the Unicode upper case of the first character, drawn as text ($got)"
        else
            no "LC_ALL=$loc: the initials are $got, not $want_i"
        fi
        got=$(jq -c '[.[].strip[0:1]]' <<<"$out")
        if [[ $got == "$want_s" ]]; then
            ok "LC_ALL=$loc: the strip begins with the same initial (the first letter of ß, S)"
        else
            no "LC_ALL=$loc: the strips begin with $got, not $want_s"
        fi
    else
        no "LC_ALL=$loc: ink-scratch list failed"
    fi
done
# the dock and the strip draw the initial through :text (which reads backslash sequences, never markup), not :markup
yuck="$root/build_files/system_files/etc/skel/.config/eww/eww.yuck"
if grep -q '(label :text {w.initial})' "$yuck" && ! grep -n 'initial' "$yuck" | grep -q ':markup'; then
    ok "the dock draws the initial through a label's :text, with no :markup"
else
    no "the dock does not draw the initial through (label :text {w.initial}), or a :markup reads it"
fi

case_ strip-title
bin="$tmp/strip-bin"
mkdir -p "$bin"
# titles holding a backslash before n, a backslash before u{41}, the markup <b> and &amp;, a long title holding a
# backslash past its 20th character, and a plain one
cat >"$bin/swaymsg" <<'EOF'
#!/bin/sh
[ "$1 $2" = "-t get_tree" ] || exit 1
cat <<'TREE'
{"nodes":[{"name":"__i3","nodes":[{"name":"__i3_scratch","floating_nodes":[
 {"id":21,"name":"a\\nb","app_id":"alpha"},
 {"id":22,"name":"\\u{41}x","app_id":"beta"},
 {"id":23,"name":"<b>bold</b> &amp; x","app_id":"gamma"},
 {"id":24,"name":"abcdefghijklmnopqrst\\uvwxyz","app_id":"delta"},
 {"id":25,"name":"Plain","app_id":null}]}]}]}
TREE
EOF
chmod 0755 "$bin/swaymsg"
cat >"$tmp/strip-want.json" <<'EOF'
["A  a\\\\nb", "B  \\\\u{41}x", "G  <b>bold</b> &amp; x", "D  abcdefghijklmnopqrst\\\\uvwxyz", "?  Plain"]
EOF
if out=$(PATH="$bin:/usr/bin:/bin" bash "$SCRATCH" list); then
    want=$(jq -c . "$tmp/strip-want.json")
    got=$(jq -c '[.[].strip]' <<<"$out")
    if [[ $got == "$want" ]]; then ok "the strip's text is the initial and the title as written, each backslash written twice ($got)"
    else no "the strip's texts are $got, not $want"; fi
    got=$(jq -c '[.[].name]' <<<"$out")
    want='["a\\nb","\\u{41}x","<b>bold</b> &amp; x","abcdefghijklmnopqrst\\uvwxyz","Plain"]'
    if [[ $got == "$want" ]]; then ok "the names, drawn by the tooltips, are the titles unchanged"
    else no "the names are $got, not $want"; fi
else
    no "ink-scratch list failed"
fi
if grep -q '(label :limit-width 24 :text {w.strip})' "$yuck" && ! grep -q 'w\.name}")' "$yuck"; then
    ok "the strip draws its text through (label :limit-width 24 :text {w.strip}), and no label builds it from the raw name"
else
    no "the strip does not draw (label :limit-width 24 :text {w.strip}), or a label still draws \${w.name}"
fi

case_ winpill-cleanup
# the cleanup function as written in the script, run with each value; kill, pkill and hide are stand-ins that record
fn="$tmp/winpill-cleanup.bash"
{
    grep -E '^digits_only\(\) ' "$WINPILL"
    grep -E '^\s*cleanup\(\) ' "$WINPILL"
} >"$fn"
if [[ $(wc -l <"$fn") -ne 2 ]]; then
    no "digits_only and cleanup are not each one line of $WINPILL"
else
    for value in '' x 12a -1 ' 5' '5 ' 0 00 0x10 '1;2' $'1\n2' '+3' 4242 007; do
        sent=$(bash -c '
            kill() { echo "kill $*"; }; pkill() { echo "pkill $*"; }; hide() { :; }
            source "$1"; poll=""; sub=$2; cleanup' _ "$fn" "$value")
        case $value in
            4242) expect=$'pkill -P 4242\nkill 4242' ;;
            007) expect=$'pkill -P 007\nkill 007' ;;
            *) expect='' ;;
        esac
        shown=$(printf '%q' "$value")
        if [[ $sent == "$expect" ]]; then ok "process number $shown: ${expect:-no signal}" | tr '\n' ' '; echo
        else no "process number $shown: sent [$(tr '\n' ' ' <<<"$sent")], not [$(tr '\n' ' ' <<<"$expect")]"; fi
        # the poll loop's number, the same way: the process itself is signalled only for digits greater than zero
        sent=$(bash -c '
            kill() { echo "kill $*"; }; pkill() { echo "pkill $*"; }; hide() { :; }
            source "$1"; poll=$2; sub=""; cleanup' _ "$fn" "$value")
        case $value in
            4242 | 007) expect="kill $value" ;;
            *) expect='' ;;
        esac
        if [[ $sent == "$expect" ]]; then ok "poll loop's number $shown: ${expect:-no signal}"
        else no "poll loop's number $shown: sent [$(tr '\n' ' ' <<<"$sent")], not [$expect]"; fi
    done
fi
bin="$tmp/winpill-bin"
run="$tmp/winpill-run"
mkdir -p "$bin" "$run"
# the window manager: its tree is slow to come while $tmp/slow exists (the watcher is still placing the buttons for the
# first time), and its event subscription ends by itself after two seconds; the widget program and pkill only record
printf '%s\n' '#!/bin/sh' \
    'case "$*" in' \
    "    '-t get_tree -r') [ -e '$tmp/slow' ] && sleep 1.5; echo '{}' ;;" \
    "    '-t subscribe -m '*) exec sleep 2 ;;" \
    "    *) echo '[]' ;;" \
    'esac' >"$bin/swaymsg"
printf '%s\n' '#!/bin/sh' "printf '%s\\n' \"\$*\" >>'$tmp/eww.log'" >"$bin/eww"
printf '%s\n' '#!/bin/sh' "printf '%s\\n' \"\$*\" >>'$tmp/pkill.log'" >"$bin/pkill"
chmod 0755 "$bin/swaymsg" "$bin/eww" "$bin/pkill"
# start the watcher, signal it after $1 seconds, wait for its end
watch_then_term() {
    local pid
    rm -f "$tmp/pkill.log"
    PATH="$bin:/usr/bin:/bin" XDG_RUNTIME_DIR="$run" bash "$WINPILL" watch </dev/null >/dev/null 2>&1 &
    pid=$!
    sleep "$1"
    kill -TERM "$pid"
    wait "$pid" || true
}
touch "$tmp/slow"
watch_then_term 0.5
if [[ ! -s $tmp/pkill.log ]]; then ok "ended while placing the buttons: pkill not started"
else no "ended while placing the buttons: pkill started with: $(tr '\n' ' ' <"$tmp/pkill.log")"; fi
rm -f "$tmp/slow"
watch_then_term 1
if [[ $(cat "$tmp/pkill.log" 2>/dev/null) =~ ^-P\ [1-9][0-9]*$ ]]; then
    ok "ended in its event loop: the loop's children stopped ($(cat "$tmp/pkill.log"))"
else
    no "ended in its event loop: pkill started with: $(tr '\n' ' ' <"$tmp/pkill.log" 2>/dev/null || true)"
fi
sleep 2.5   # the stand-ins left running by the watcher's loops end by themselves

case_ winpill-negative
# the window pill copied beside a stand-in of the screens script (which maps an output to eww's monitor number), with
# stand-ins of the window manager (one output at OX,OY holding a tabbed group whose focused window has a title bar) and
# of the widget program, which records what it is asked
wp="$tmp/winpill-scripts"
bin="$tmp/winpill-neg-bin"
run="$tmp/winpill-neg-run"
mkdir -p "$wp" "$bin" "$run"
cp "$WINPILL" "$wp/winpill"
printf '%s\n' '#!/bin/sh' 'echo "DP-9 0"' >"$wp/screens"
cat >"$bin/swaymsg" <<'EOF'
#!/bin/sh
case "$*" in
    "-t get_tree -r") cat "$PILL_TREE" ;;
    "-t get_workspaces -r") cat "$PILL_WS" ;;
    *) echo '[]' ;;
esac
EOF
# shellcheck disable=SC2016 # written for the stand-in, expanded when it runs
printf '%s\n' '#!/bin/sh' 'printf "%s\n" "$*" >>"$PILL_LOG"' >"$bin/eww"
chmod 0755 "$wp/winpill" "$wp/screens" "$bin/swaymsg" "$bin/eww"
# pill OX OY WIDTH: place the buttons for a window on an output at OX,OY whose tab is WIDTH wide; the eww commands asked
pill() {
    local ox=$1 oy=$2 w=$3
    jq -n --argjson x "$ox" --argjson y "$oy" --argjson w "$w" '{nodes: [{type: "output", name: "DP-9",
        rect: {x: $x, y: $y}, nodes: [{type: "workspace", layout: "splith", nodes: [{layout: "tabbed",
        rect: {x: ($x + 12), y: ($y + 40)}, nodes: [{pid: 4242, focused: true, name: "Title", fullscreen_mode: 0,
        deco_rect: {x: 0, y: 0, width: $w, height: 28}}]}]}]}]}' >"$tmp/pill-tree.json"
    jq -n --argjson x "$ox" --argjson y "$oy" '[{output: "DP-9", visible: true, rect: {x: ($x + 12), y: ($y + 12)}}]' \
        >"$tmp/pill-ws.json"
    rm -f "$tmp/pill.log" "$run/ink-winpill.last"
    PILL_TREE="$tmp/pill-tree.json" PILL_WS="$tmp/pill-ws.json" PILL_LOG="$tmp/pill.log" PATH="$bin:/usr/bin:/bin" \
        XDG_RUNTIME_DIR="$run" bash "$wp/winpill" show </dev/null >/dev/null 2>&1 || true
    { grep -E '^--no-daemonize open winpill-(l|r) ' "$tmp/pill.log" 2>/dev/null || true; } | cut -d' ' -f2-3,6-7 | tr '\n' ';'
}
want='open winpill-l --pos 356x41;open winpill-r --pos 440x41;'
for at in '0 0' '2560 1440' '-1920 0' '0 -1080' '-1920 -1080'; do
    # shellcheck disable=SC2086 # two numbers
    got=$(pill $at 800)
    if [[ $got == "$want" ]]; then ok "a screen at $at: the two buttons placed ($got)"
    else no "a screen at $at: the buttons asked are [$got], not [$want]"; fi
done
# a size is never negative: a tab whose width is not digits gets no buttons
got=$(pill -1920 0 -800)
if [[ -z $got ]]; then ok "a tab width of -800: no buttons"; else no "a tab width of -800: the buttons asked are [$got]"; fi

case_ game-quiet
# the window pill and the expose script copied beside a stand-in of the screens script, with stand-ins of the window
# manager (it records every question; its subscription follows a file of events), of the widget program and of grim
gq="$tmp/gq"
mkdir -p "$gq"/{s,bin,home,run}
chmod 0700 "$gq/run"
cp "$WINPILL" "$gq/s/winpill"
cp "$EXPOSE" "$gq/s/expose"
printf '%s\n' '#!/bin/sh' 'echo "DP-9 0"' >"$gq/s/screens"
cat >"$gq/bin/swaymsg" <<'EOS'
#!/bin/sh
case "$*" in
    "-t subscribe "*) [ -e "$GQ/sub-ends" ] && exit 0; exec tail -n +1 -f "$GQ/events" ;;
esac
printf '%s\n' "$*" >>"$GQ/swaymsg.log"
case "$*" in
    "-t get_tree"*) echo '{"nodes":[{"type":"output","name":"DP-9","rect":{"x":0,"y":0},"nodes":[{"type":"workspace","layout":"splith","nodes":[{"layout":"tabbed","rect":{"x":12,"y":40},"nodes":[{"id":7,"pid":4242,"focused":true,"visible":true,"name":"Title","fullscreen_mode":0,"rect":{"x":12,"y":68,"width":800,"height":600},"deco_rect":{"x":0,"y":0,"width":800,"height":28}}]}]}]}]}' ;;
    "-t get_workspaces -r") echo '[{"output":"DP-9","visible":true,"rect":{"x":12,"y":12}}]' ;;
esac
EOS
cat >"$gq/bin/eww" <<'EOS'
#!/bin/sh
printf '%s\n' "$*" >>"$GQ/eww.log"
case "$*" in
    "close winpill-l winpill-r"*) [ -e "$GQ/close-fails" ] && exit 1; rm -f "$GQ/open" ;;
    *" open winpill-r "*) : >"$GQ/open" ;;
    active-windows) [ ! -e "$GQ/no-answer" ] || exit 1; [ ! -e "$GQ/open" ] || echo 'winpill-r: winpill-r' ;;
esac
exit 0
EOS
cat >"$gq/bin/grim" <<'EOS'
#!/bin/sh
printf '%s\n' "$*" >>"$GQ/grim.log"
for out; do :; done
echo png >"$out"
EOS
chmod 0755 "$gq"/bin/* "$gq"/s/*
MARK="$gq/run/ink-game-mode.quiet"
gq_env=(GQ="$gq" HOME="$gq/home" XDG_CACHE_HOME="$gq/home/cache" XDG_RUNTIME_DIR="$gq/run" PATH="$gq/bin:/usr/bin:/bin")
gq_run() { env "${gq_env[@]}" "$@"; }
gq_clear() { rm -f "$gq"/{swaymsg,eww,grim}.log; }
# started by env and setsid themselves, so that $! leads the watcher's process group
gq_start() {
    : >"$gq/events"; gq_clear
    env "${gq_env[@]}" setsid bash "$gq/s/$1" watch </dev/null >/dev/null 2>&1 &
    gq_pid=$!
}
gq_stop() { kill -TERM -- "-$gq_pid" 2>/dev/null || true; wait "$gq_pid" 2>/dev/null || true; }
# within MS CMD...: CMD succeeds within MS milliseconds
within() { local end=$(($(date +%s%3N) + $1)); shift; until "$@"; do (($(date +%s%3N) < end)) || return 1; sleep 0.05; done; }
logged() { grep -q -- "$2" "$gq/$1.log" 2>/dev/null; }
looked() { logged swaymsg 'get_tree\|get_workspaces'; }
count() { local n; n=$(grep -c -- "$2" "$gq/$1.log" 2>/dev/null) || :; echo "${n:-0}"; }

gq_start winpill
if within 3000 logged eww '^--no-daemonize open winpill-r '; then ok "buttons: placed before the game"; else no "buttons: not placed before the game"; fi
sleep 0.5; gq_clear
touch "$MARK"
if within 2500 logged eww '^close winpill-l winpill-r'; then ok "buttons: taken away when the mark appears"; else no "buttons: not taken away when the mark appears"; fi
sleep 0.5; gq_clear
echo event >>"$gq/events"
sleep 2.5
if looked; then no "buttons: a position looked up with the mark there: $(tr '\n' ';' <"$gq/swaymsg.log")"
else ok "buttons: with the mark there, no position looked up, at a look of each second nor at an event"; fi
if [[ -s $gq/eww.log ]]; then no "buttons: the widget program asked again with the mark there: $(tr '\n' ';' <"$gq/eww.log")"
else ok "buttons: taken away once, the widget program not asked again"; fi
rm -f "$MARK"
if within 3000 logged eww '^--no-daemonize open winpill-r '; then ok "buttons: placed again within 3 s of the mark's removal, with no event"
else no "buttons: not placed again within 3 s of the mark's removal"; fi
# a close that the widget program refused, then one after which it does not say what is open: asked again at the next look
for kind in close-fails no-answer; do
    if ! within 3000 test -e "$gq/open"; then no "buttons: not there before '$kind'"; fi
    sleep 0.5; gq_clear
    touch "$gq/$kind" "$MARK"
    sleep 3.5
    n=$(count eww '^close winpill-l winpill-r')
    rm -f "$gq/$kind"
    sleep 1.8; gq_clear; sleep 2.5
    if ((n >= 2)) && [[ ! -e $gq/open ]] && ! logged eww '^close '; then ok "buttons: '$kind': the close asked again ($n times), and no more once they are gone"
    else no "buttons: '$kind': the close asked $n times, then [$(cat "$gq/eww.log" 2>/dev/null | tr '\n' ';')], still open: $([[ -e $gq/open ]] && echo yes || echo no)"; fi
    rm -f "$MARK"
done
gq_stop
touch "$MARK"; rm -f "$gq/run/ink-winpill.last"; gq_clear
gq_run bash "$gq/s/winpill" show </dev/null >/dev/null 2>&1 || true
gq_run bash "$gq/s/winpill" show </dev/null >/dev/null 2>&1 || true
if ! looked && [[ $(count eww '^close winpill-l winpill-r') == 1 && $(count eww '\(^\| \)open ') == 0 ]]; then
    ok "buttons: two placings with the mark there close them once and look up nothing"
else no "buttons: two placings with the mark there: eww [$(tr '\n' ';' <"$gq/eww.log" 2>/dev/null || true)]"; fi

# the mark counts only as a regular file of a usable runtime folder
rm -f "$MARK"
for kind in folder link shared-folder; do
    case $kind in
        folder) mkdir "$MARK" ;;
        link) : >"$gq/target"; ln -s "$gq/target" "$MARK" ;;
        shared-folder) : >"$MARK"; chmod 0777 "$gq/run" ;;
    esac
    rm -f "$gq/run/ink-winpill.last"; gq_clear
    gq_run bash "$gq/s/winpill" show </dev/null >/dev/null 2>&1 || true
    if looked; then ok "buttons: a mark in the form '$kind' does not pause them"; else no "buttons: paused by a mark: $kind"; fi
    chmod 0700 "$gq/run"; rm -rf "$MARK" "$gq/target"
done

# the thumbnails: a game that is there at the start of the watcher, then comes and goes
touch "$MARK"
gq_start expose
sleep 1.5; echo event >>"$gq/events"; sleep 1.5
if ! looked && [[ ! -e $gq/grim.log ]]; then ok "thumbnails: none taken with the mark there, at the start nor at an event"
else no "thumbnails: taken with the mark there"; fi
rm -f "$MARK"
if within 3000 logged grim '7\.png'; then ok "thumbnails: taken within 3 s of the mark's removal, with no event"
else no "thumbnails: none within 3 s of the mark's removal"; fi
sleep 0.5; gq_clear
# feature 0017 R-41: how often the watcher's shells were woken, whatever they then did
woken() { local p n=0 c; for p in $(pgrep -g "$gq_pid" -x bash); do c=$(awk '/^voluntary/ { print $2 }' "/proc/$p/status" 2>/dev/null) || c=0; n=$((n + c)); done; echo "$n"; }
before=$(woken)
sleep 3.5
after=$(woken)
if [[ ! -e $gq/grim.log ]]; then ok "thumbnails: with no event and no mark, none taken again"
else no "thumbnails: taken again with no event"; fi
if ((before > 0 && after == before)); then ok "thumbnails: with no event and no mark, the watcher is not woken"
else no "thumbnails: with no event and no mark, the watcher was woken $((after - before)) times in 3.5 s"; fi
echo event >>"$gq/events"
if within 3000 logged grim '7\.png'; then ok "thumbnails: an event still takes them"; else no "thumbnails: an event takes none"; fi
touch "$MARK"; sleep 1.5; gq_clear
for _ in 1 2 3; do echo event >>"$gq/events"; sleep 0.7; done
if [[ ! -e $gq/grim.log ]] && ! looked; then ok "thumbnails: none taken at events once the mark appears"
else no "thumbnails: taken after the mark appeared"; fi
# events that never leave half a second between them must not hold back the first thumbnail after the game
(for _ in $(seq 1 80); do echo event >>"$gq/events"; sleep 0.1; done) &
feeder=$!
sleep 1
rm -f "$MARK"
if within 3000 logged grim '7\.png'; then ok "thumbnails: taken within 3 s of the removal while events keep coming"
else no "thumbnails: none within 3 s of the removal while events keep coming"; fi
kill "$feeder" 2>/dev/null || true; wait "$feeder" 2>/dev/null || true
gq_stop
touch "$MARK"; gq_clear
gq_run bash "$gq/s/expose" capture </dev/null >/dev/null 2>&1 || true
if logged grim '7\.png'; then ok "thumbnails: opening the view (not the watcher) still takes them"
else no "thumbnails: 'expose capture' takes none with the mark there"; fi
rm -f "$MARK"
touch "$gq/sub-ends"; rc=0
gq_run timeout 10 bash "$gq/s/expose" watch </dev/null >/dev/null 2>&1 || rc=$?
if [[ $rc == 0 ]]; then ok "thumbnails: the watcher ends with its subscription"; else no "thumbnails: the watcher did not end (status $rc)"; fi

case_ guard-mark
# the guard copied beside a stand-in of the recovery, which records when it starts and ends; ss is a stand-in that
# lists the widget program's sockets written in $tmp/ss.out (none at first)
g="$tmp/guard"; gbin="$tmp/guard-bin"; grun="$tmp/guard-run"
mkdir -p "$g" "$gbin" "$grun" "$tmp/other"
cp "$GUARD" "$g/ewwguard"
MARKFILE="$grun/ink-eww-stuck"
# the stand-in also records whether the mark was still there when the recovery started (the guard removes it first)
printf '%s\n' '#!/bin/bash' "echo start >>'$tmp/panic.log'" \
    "if [[ -e '$MARKFILE' || -L '$MARKFILE' ]]; then echo mark-present >>'$tmp/panic.log'; fi" \
    'sleep 0.5' "echo end >>'$tmp/panic.log'" >"$g/panic"
printf '%s\n' '#!/bin/sh' "cat '$tmp/ss.out' 2>/dev/null" >"$gbin/ss"
chmod 0755 "$g/ewwguard" "$g/panic" "$gbin/ss"
started() { local n=0; [[ -e $tmp/panic.log ]] && n=$(grep -c '^start$' "$tmp/panic.log" || true); echo "$n"; }
# the guard runs in a session of its own, so that it is stopped with its sleep (which holds the guard's lock); the next
# one starts once that lock is free
guard_on() {
    flock -w 5 "$grun/ink-ewwguard.lock" true || no "the guard's lock stayed held"
    : >"$tmp/guard.err"
    PATH="$gbin:/usr/bin:/bin" XDG_RUNTIME_DIR="$grun" setsid bash "$g/ewwguard" 2>>"$tmp/guard.err" &
    gpid=$!
}
guard_off() { kill -TERM -- "-$gpid" 2>/dev/null || true; wait "$gpid" 2>/dev/null || true; rm -rf "$MARKFILE" "$tmp/panic.log"; }
# wait_for SECONDS COMMAND...: true as soon as the command succeeds
wait_for() { local end=$((SECONDS + $1)); shift; until "$@"; do ((SECONDS >= end)) && return 1; sleep 0.1; done; }
one_start() { [[ $(started) == 1 ]] && grep -qx end "$tmp/panic.log"; }

# opens of the files of the runtime folder, seen by inotify (IN_OPEN) for $2 seconds: one name per line in $3, written
# when the time is up; $4 is created once the watch is set
cat >"$tmp/opens.py" <<'PY'
import ctypes, os, select, struct, sys, time
folder, seconds, out, ready = sys.argv[1], float(sys.argv[2]), sys.argv[3], sys.argv[4]
libc = ctypes.CDLL(None, use_errno=True)
fd = libc.inotify_init1(0o4000)
if fd < 0 or libc.inotify_add_watch(fd, os.fsencode(folder), 0x20) < 0:
    sys.exit("inotify: " + os.strerror(ctypes.get_errno()))
open(ready, "w").close()
names, end = [], time.monotonic() + seconds
while (left := end - time.monotonic()) > 0:
    if select.select([fd], [], [], left)[0]:
        data, i = os.read(fd, 65536), 0
        while i < len(data):
            _, mask, _, size = struct.unpack_from("iIII", data, i)
            names.append(data[i + 16:i + 16 + size].rstrip(b"\0").decode("utf-8", "replace"))
            i += 16 + size
with open(out, "w") as f:
    f.write("".join(n + "\n" for n in names))
PY
# the mark is made first, then the watch is set, then the guard starts: any open of the mark is the guard's
: >"$MARKFILE"
python3 -I "$tmp/opens.py" "$grun" 4 "$tmp/opens.out" "$tmp/opens.ready" &
opens_pid=$!
wait_for 5 test -e "$tmp/opens.ready" || no "the watch of opens did not start"
guard_on
if wait_for 5 one_start && [[ ! -e $MARKFILE ]] && ! grep -qx mark-present "$tmp/panic.log"; then
    ok "a mark: the mark removed, then the recovery ran"
else no "a mark: $(started) recoveries, the mark $([[ -e $MARKFILE ]] && echo still there || echo gone)"; fi
wait "$opens_pid" || no "the watch of opens failed"
if [[ -f $tmp/opens.out ]] && ! grep -qx "ink-eww-stuck" "$tmp/opens.out"; then
    ok "a mark: the guard never opened it (opens seen in the runtime folder: [$(sort -u "$tmp/opens.out" | tr '\n' ' ')])"
else no "a mark: it was opened ($(grep -cx "ink-eww-stuck" "$tmp/opens.out" 2>/dev/null) times): the guard reads the mark"; fi
sleep 2.5
if [[ $(started) == 1 ]]; then ok "one mark: one recovery"; else no "one mark: $(started) recoveries"; fi
guard_off

# reported: the guard's own line for that kind (a line of another program naming the mark does not count)
reported() { grep -c -x -F "ewwguard: ignored $MARKFILE: $1" "$tmp/guard.err" || true; }
for kind in link folder; do
    guard_on
    echo kept >"$tmp/other/target"
    if [[ $kind == link ]]; then ln -s "$tmp/other/target" "$MARKFILE"; else mkdir "$MARKFILE"; fi
    sleep 3.5
    if [[ $(started) == 0 && -e $MARKFILE && $(cat "$tmp/other/target") == kept ]] \
        && [[ $(reported "a $kind") -ge 1 && $(grep -c . "$tmp/guard.err") == "$(reported "a $kind")" ]]; then
        ok "a mark that is a $kind: ignored, left as it is, and reported ($(head -n1 "$tmp/guard.err"))"
    else
        no "a mark that is a $kind: $(started) recoveries, report [$(head -n1 "$tmp/guard.err")]"
    fi
    if [[ $(reported "a $kind") == 1 ]]; then ok "a mark that is a $kind: reported once"
    else no "a mark that is a $kind: reported $(reported "a $kind") times"; fi
    guard_off
done

# a file of another user: in a user namespace, a file of root's bind-mounted on the mark is owned by an unmapped user
if unshare -rm true 2>/dev/null; then
    : >"$tmp/guard.err"
    : >"$MARKFILE"
    # shellcheck disable=SC2016 # expanded by the shell in the namespace
    unshare -rm bash -c 'mount --bind /etc/hostname "$1" || exit 3
        PATH="$2:/usr/bin:/bin" XDG_RUNTIME_DIR="$3" timeout 3.5 bash "$4" 2>>"$5"; exit 0' _ \
        "$MARKFILE" "$gbin" "$grun" "$g/ewwguard" "$tmp/guard.err" || no "the namespace could not be set up"
    # (the guard cannot remove a mount point either; what tells it acted on its own check is its report)
    if [[ $(started) == 0 && $(grep -c -F "ewwguard: ignored $MARKFILE: not a regular file of " "$tmp/guard.err") -ge 1 ]]; then
        ok "a mark that is a file of another user: ignored and reported ($(head -n1 "$tmp/guard.err"))"
    else
        no "a mark that is a file of another user: $(started) recoveries, report [$(head -n1 "$tmp/guard.err")]"
    fi
    rm -f "$MARKFILE" "$tmp/panic.log"
else
    no "no user namespace here: the case of another user's file cannot run"
fi

# a recovery already running (the recovery key's, a process named panic) is not started a second time
cp /usr/bin/sleep "$tmp/other/panic"
"$tmp/other/panic" 4 &
keypanic=$!
guard_on
: >"$MARKFILE"
sleep 2.5
if [[ $(started) == 0 && -e $MARKFILE ]]; then ok "while a recovery runs: none started, the mark kept"
else no "while a recovery runs: $(started) recoveries started"; fi
wait "$keypanic" 2>/dev/null || true
if wait_for 5 one_start && [[ ! -e $MARKFILE ]]; then ok "once it ended: the mark's recovery ran once"
else no "once it ended: $(started) recoveries"; fi
guard_off

# the check of two widget daemons is kept: two processes listening for two checks in a row run the recovery
printf '%s\n' 'u_str LISTEN 0 0 @eww-server_x 1 * 0 users:(("eww-wayland",pid=111,fd=9))' \
    'u_str LISTEN 0 0 @eww-server_x 2 * 0 users:(("eww-wayland",pid=222,fd=9))' >"$tmp/ss.out"
guard_on
if wait_for 10 one_start; then ok "two daemons: the recovery ran"; else no "two daemons: $(started) recoveries"; fi
guard_off
rm -f "$tmp/ss.out"

case_ dash-lock-removal
# dash copied with stand-ins of the widget program and the window manager (they record, nothing else), in a runtime
# folder of its own; a lock 60 s old stands for one left over by a command that was killed
dl="$tmp/dl"
mkdir -p "$dl/s" "$dl/bin" "$dl/run"
chmod 0700 "$dl/run"
cp "$DASH" "$dl/s/dash"
printf '%s\n' '#!/bin/sh' "echo \"\$*\" >>'$dl/eww.log'" >"$dl/bin/eww"
printf '%s\n' '#!/bin/sh' "echo \"\$*\" >>'$dl/swaymsg.log'" >"$dl/bin/swaymsg"
chmod 0755 "$dl/s/dash" "$dl/bin/eww" "$dl/bin/swaymsg"
DLOCK="$dl/run/ink-dash.lock.d"
mkdir "$DLOCK"
touch -d '60 seconds ago' "$DLOCK"
# run with the locale of the session that runs the test; with LANG=fr_FR.UTF-8 the case also shows that the age of the
# lock is read whatever the locale's decimal sign (find -mmin +0.75 is refused under such a locale)
dash_close() { PATH="$dl/bin:/usr/bin:/bin" XDG_RUNTIME_DIR="$dl/run" timeout 20 bash "$dl/s/dash" close </dev/null >/dev/null 2>&1 || true; }
exec 7>>"$dl/run/ink-dash.lock.reap"
flock 7
dash_close
if [[ -d $DLOCK && -n $(LC_ALL=C find "$DLOCK" -maxdepth 0 -mmin +0.9) ]]; then
    ok "while another holds the removal's flock: the left-over lock stays as it was"
else no "while another holds the removal's flock: the left-over lock was removed or replaced"; fi
if grep -q '^close dashboard launcher expose$' "$dl/eww.log" 2>/dev/null; then ok "the close was still asked"
else no "the close was not asked"; fi
exec 7>&-
dash_close
if [[ ! -e $DLOCK ]]; then ok "once the flock is free: the left-over lock removed (and the lock dash took, released)"
else no "once the flock is free: the left-over lock is still there"; fi
# a slow close then a slow opening of a widget program that is late hold it for up to 36 s (the limits added up)
mkdir "$DLOCK"
touch -d '36 seconds ago' "$DLOCK"
dash_close
if [[ -d $DLOCK ]]; then ok "a lock held for 36 s by a slow command: left to it"; else no "a lock held for 36 s by a slow command: removed"; fi

case_ dash-writable-reap
# `dash open launcher` beside stand-ins of the scripts it starts and of the widget program (which lists the launcher as
# open), with a left-over lock 20 s old and, in the place of ink-dash.lock.reap, each kind of file
dw="$tmp/dw"
mkdir -p "$dw/s" "$dw/bin" "$dw/run"
chmod 0700 "$dw/run"
cp "$DASH" "$dw/s/dash"
for f in apps expose; do printf '%s\n' '#!/bin/sh' ':' >"$dw/s/$f"; done
# shellcheck disable=SC2016 # written for the stand-ins, expanded when they run
{
    printf '%s\n' '#!/bin/sh' '[ "$1" = map ] && echo "HEADLESS-1 0"' >"$dw/s/screens"
    printf '%s\n' '#!/bin/sh' "echo \"\$*\" >>'$dw/eww.log'" '[ "$1" = active-windows ] && echo "launcher: launcher-wide"' \
        'exit 0' >"$dw/bin/eww"
    printf '%s\n' '#!/bin/sh' '[ "$2" = get_outputs ] && echo '"'"'[{"name":"HEADLESS-1","active":true,"focused":true,"rect":{"width":1920,"height":1080}}]'"'" \
        'exit 0' >"$dw/bin/swaymsg"
    printf '%s\n' '#!/bin/sh' "echo \"\$*\" >>'$dw/rm.log'" 'exec /usr/bin/rm "$@"' >"$dw/bin/rm"
}
chmod 0755 "$dw/s/"* "$dw/bin/"*
WLOCK="$dw/run/ink-dash.lock.d" REAP="$dw/run/ink-dash.lock.reap"
# (dw_rc is 124 when the open did not end by itself: it waits for its lock 2 s and what the 20 tries take)
dw_open() {
    dw_rc=0
    PATH="$dw/bin:/usr/bin:/bin" XDG_RUNTIME_DIR="$dw/run" timeout 20 "$@" bash "$dw/s/dash" open launcher </dev/null >/dev/null 2>&1 || dw_rc=$?
}
dw_reset() {
    rm -rf "$dw/run/"* "$dw/target" "$dw/eww.log" "$dw/rm.log"
    mkdir "$WLOCK"
    touch -d '60 seconds ago' "$WLOCK"
}
opened() { grep -q '^--no-daemonize open launcher-wide --id launcher ' "$dw/eww.log" 2>/dev/null; }
for mode in 664 620 602 666; do
    dw_reset
    echo old >"$REAP"; chmod "$mode" "$REAP"
    dw_open env
    if opened && [[ ! -e $WLOCK && $(stat -c %a "$REAP") == 600 && ! -s $REAP ]]; then
        ok "a removal file of mode $mode: created again, private and empty; the left-over lock removed, the launcher opened"
    else no "a removal file of mode $mode: opened=$(opened && echo yes || echo no), $(cd "$dw/run" && stat -c '%n %a %s' ink-* | tr '\n' ';')"; fi
done
# a private one is used as it is: the same file after the lock was removed under it
dw_reset
: >"$REAP"; chmod 0600 "$REAP"
before=$(stat -c %i "$REAP")
dw_open env
if opened && [[ ! -e $WLOCK && $(stat -c '%i %a' "$REAP" 2>/dev/null) == "$before 600" && ! -e $dw/rm.log ]]; then
    ok "a private removal file: the same one is used, never removed; the left-over lock removed, the launcher opened"
else no "a private removal file: opened=$(opened && echo yes || echo no), removals tried [$(cat "$dw/rm.log" 2>/dev/null)], it is now [$(stat -c '%i %a' "$REAP" 2>&1)], was [$before 600]"; fi
# remove_writable, dash's own text, when another command replaces the file between its opening and the flock: the file now
# there, which that command may hold, stays
fn=$(sed -n -e '/^rt_private() /p' -e '/^remove_writable() {/,/^}/p' "$DASH")
dw_reset
echo old >"$REAP"; chmod 0664 "$REAP"
# shellcheck disable=SC2016 # expanded by the shell that runs the functions
got=$(cd "$dw/run" && bash -c "$fn"'
flock() { mv ink-dash.lock.reap opened; echo new >ink-dash.lock.reap; chmod 0664 ink-dash.lock.reap; command flock "$@"; }
remove_writable ink-dash.lock.reap || :
cat ink-dash.lock.reap' 2>&1) || true
if [[ $got == new && -e $dw/run/opened ]]; then ok "a removal file replaced after it was opened: the new one stays"
else no "a removal file replaced after it was opened: [$got] is left"; fi
# what is not a regular file of this user stays as it is, and so does the lock: the open is not made. The other user's
# file is one of the kernel's that everybody may write to (root's, 0666), where there is one
foreign=/etc/passwd
for f in /proc/sys/kernel/ns_last_pid /proc/pressure/cpu; do if [[ -f $f && ! -O $f && $(stat -c %a "$f") == 666 ]]; then foreign=$f; break; fi; done
[[ $foreign != /etc/passwd ]] || echo "  note: no file of another user that others may write to: the owner's test of dash is not shown to matter"
echo old >"$tmp/dw.other"
for kind in link folder pipe "in use" "another user's"; do
    dw_reset
    echo old >"$dw/target"; chmod 0664 "$dw/target"
    run=(env)
    case $kind in
        link) ln -s "$dw/target" "$REAP" ;;
        folder) mkdir "$REAP"; chmod 0775 "$REAP" ;;
        pipe) mkfifo "$REAP"; chmod 0664 "$REAP" ;;
        "in use") echo old >"$REAP"; chmod 0664 "$REAP"; exec 7<"$REAP"; flock 7 ;;
        "another user's")   # a file of root's bind-mounted there, in a namespace where root is not mapped
            : >"$REAP"
            # shellcheck disable=SC2016 # expanded by the shell in the namespace
            run=(unshare --user --map-current-user --keep-caps --mount bash -c 'mount --bind "$1" "$0" && [[ ! -O $0 ]] || exit 9; shift; "$@"; stat -c "%a %s" "$0" >"$0.seen"' "$REAP" "$foreign") ;;
    esac
    before=$(stat -c '%i %a %s %F' "$REAP")
    dw_open "${run[@]}"
    [[ $kind == "in use" ]] && exec 7<&-
    if [[ $kind == "another user's" && $(cat "$REAP.seen" 2>/dev/null) != "$(stat -c '%a %s' "$foreign")" ]]; then
        no "a removal file that is $kind: the case could not be set up, or the file was changed"
    elif ! opened && [[ $dw_rc != 124 && ! -e $dw/rm.log && -d $WLOCK && $(stat -c '%i %a %s %F' "$REAP") == "$before" && $(stat -c '%a %s' "$dw/target") == "664 4" ]]; then
        ok "a removal file that is $kind: left as it is, its removal not even tried, its target untouched; the left-over lock stays"
    else no "a removal file that is $kind: opened=$(opened && echo yes || echo no), ended with $dw_rc, removals tried [$(cat "$dw/rm.log" 2>/dev/null)], it is now [$(stat -c '%i %a %s %F' "$REAP" 2>&1)], was [$before]"; fi
done

case_ late-answer
# R-4: every opening of the five scripts, on every branch, is one that never starts a widget program
folder="$root/build_files/system_files/etc/skel/.config/eww/scripts"
for f in dash screens winpill popopen wslayout; do
    opens=$(grep -v '^[[:space:]]*#' "$folder/$f" | grep -oE '\beww( +--[a-z-]+)* +open(-many)?\b' || true)
    if [[ -n $opens ]] && ! grep -qv -- '--no-daemonize' <<<"$opens"; then
        ok "$f: each of its $(wc -l <<<"$opens") openings carries --no-daemonize"
    else
        no "$f: openings without --no-daemonize, or none found: [$(tr '\n' ';' <<<"$opens")]"
    fi
done
others=$(grep -rnE '^[^#]*\beww +open(-many)?\b' "$folder" || true)
if [[ -z $others ]]; then ok "no other script of the session opens a window without it"
else no "openings that may start a widget program: $others"; fi
# R-5: `dash open launcher` beside stand-ins; the answer to the opening is late (the command's status 1) and the window
# is listed only from LISTED_AT seconds after the opening (never when empty)
la="$tmp/la"
mkdir -p "$la/s" "$la/bin" "$la/run"
chmod 0700 "$la/run"
cp "$DASH" "$la/s/dash"
for f in apps expose; do printf '%s\n' '#!/bin/sh' ':' >"$la/s/$f"; done
cp "$dw/s/screens" "$la/s/screens"
cp "$dw/bin/swaymsg" "$la/bin/swaymsg"
sed -i "2i echo \"\$*\" >>'$la/swaymsg.log'" "$la/bin/swaymsg"
cat >"$la/bin/eww" <<EOF
#!/bin/bash
echo "\$*" >>'$la/eww.log'
[[ \$1 == --no-daemonize ]] && shift
case \$1 in
    open) echo opened >'$la/opened'; exit "\$OPEN_STATUS" ;;
    active-windows)
        [[ -n \$LISTED_AT && -s '$la/opened' ]] || exit 0
        age=\$((\$(date +%s%3N) - \$(date -r '$la/opened' +%s%3N)))
        ((age >= LISTED_AT * 1000)) && echo 'launcher: launcher-wide' ;;
    close) exec sleep "\${CLOSE_SECONDS:-0}" ;;
esac
exit 0
EOF
chmod 0755 "$la/s/"* "$la/bin/"*
# late_open STATUS LISTED_AT: `dash open launcher` with that status of the opening; then how long it took (ms), the last binding mode it asked (mode) and how many times it asked for the windows (queries)
late_open() {
    local start
    : >"$la/eww.log"; : >"$la/swaymsg.log"; : >"$la/opened"
    start=$(date +%s%3N)
    OPEN_STATUS=$1 LISTED_AT=$2 PATH="$la/bin:/usr/bin:/bin" XDG_RUNTIME_DIR="$la/run" \
        timeout 20 bash "$la/s/dash" open launcher </dev/null >/dev/null 2>&1 || true
    ms=$(($(date +%s%3N) - start))
    mode=$(sed -n 's/^-q mode //p' "$la/swaymsg.log" | tail -n1)
    queries=$(grep -c '^active-windows$' "$la/eww.log" || true)
}
late_open 1 1
if [[ $mode == launcher-pinned ]]; then
    ok "a late answer, the window listed after 1 s: the launcher's mode entered (after $ms ms)"
else no "a late answer, the window listed after 1 s: mode [$mode] after $ms ms, $queries queries"; fi
late_open 1 ''
if [[ $mode == default ]] && ((ms >= 2000 && ms < 4500)); then
    ok "a late answer, the window never listed: looked for up to 3 s, then taken for failed (after $ms ms)"
else no "a late answer, the window never listed: mode [$mode] after $ms ms"; fi
late_open 0 ''
if [[ $mode == default && $queries == 1 ]]; then
    ok "an opening answered in time whose window is not listed: taken for failed at once"
else no "an opening answered in time, not listed: mode [$mode], $queries queries after $ms ms"; fi
late_open 0 0
if [[ $mode == launcher-pinned && $queries == 1 ]]; then ok "an opening answered in time: one query"
else no "an opening answered in time: mode [$mode], $queries queries"; fi
# `dash close`: a close that the command itself gives up on (5 s) takes no recovery; only a command that does not end
printf '%s\n' '#!/bin/sh' "echo ran >>'$la/panic.log'" >"$la/s/panic"
chmod 0755 "$la/s/panic"
for seconds in 4 20; do
    : >"$la/panic.log"
    CLOSE_SECONDS=$seconds PATH="$la/bin:/usr/bin:/bin" XDG_RUNTIME_DIR="$la/run" \
        timeout 30 bash "$la/s/dash" close </dev/null >/dev/null 2>&1 || true
    ran=$(grep -c '^ran$' "$la/panic.log" || true)
    if ((seconds == 4 && ran == 0)); then ok "a close answered after 4 s: no recovery"
    elif ((seconds == 20 && ran == 1)); then ok "a close whose command does not end: the recovery runs"
    else no "a close taking $seconds s: the recovery ran $ran times"; fi
done

case_ blocked-answer
# the function as written in try-launcher.sh, beside a stand-in of the command: AFTER seconds, then TEXT, ERROR, STATUS
ba="$tmp/blocked"
mkdir -p "$ba/bin"
sed -n '/^unanswered() {$/,/^}$/p' "${TRY:-$here/try-launcher.sh}" >"$ba/fn.bash"
cat >"$ba/bin/eww" <<'EOF'
#!/bin/bash
[[ $* == active-windows ]] || exit 9
sleep "$AFTER"
[[ -z $TEXT ]] || echo "$TEXT"
[[ -z $ERROR ]] || echo "$ERROR" >&2
exit "$STATUS"
EOF
chmod 0755 "$ba/bin/eww"
# ba_case WANTED AFTER TEXT ERROR STATUS WHAT
ba_case() {
    local got=0
    AFTER=$2 TEXT=$3 ERROR=$4 STATUS=$5 PATH="$ba/bin:/usr/bin:/bin" \
        bash -c 'source "$1" && dir=$2 && unanswered' _ "$ba/fn.bash" "$ba" 2>/dev/null || got=$?
    if [[ $got == "$1" ]]; then ok "$6: $([[ $1 == 0 ]] && echo "taken for a blocked main loop" || echo refused)"
    else no "$6: status $got, not $1"; fi
}
ba_case 0 5.2 '' 'closed the connection without an answer' 1 "an error after 5 s"
ba_case 1 0 'bar-0: bar' '' 0 "a list of windows"
ba_case 1 0 '' '' 0 "a success with nothing"
ba_case 1 0 '' '' 1 "a failure with no text"
ba_case 1 30 '' 'late' 1 "a command that does not end"

case_ poll-limits
# one stand-in under the name of each program that the polls ask. Those named in HANGS never answer: MODE=mute ends when
# it is asked to, MODE=deaf ignores that, and both have a process of their own that holds the same output
pl="$tmp/polls"
mkdir -p "$pl/bin" "$pl/home/.config/eww/scripts" "$pl/run"
chmod 0700 "$pl/run"
cp "$RT_SCRIPTS"/{caffeine,qs,notifs,audio} "$pl/home/.config/eww/scripts/"
chmod 0755 "$pl/home/.config/eww/scripts/"*
cat >"$pl/bin/standin" <<'EOF'
#!/bin/bash
name=${0##*/}
if [[ " $HANGS " == *" $name "* ]]; then
    [[ $MODE == mute ]] || trap '' TERM
    sleep 120 &
    echo "$$ $!" >>"$PIDS"
    wait
    exit 0
fi
case "$name $*" in
    'nmcli -t -f WIFI g') echo enabled ;;
    'nmcli -t -f active,ssid dev wifi list --rescan no') printf '%s\n' 'no:other' 'yes:home' ;;
    'bluetoothctl show') printf '%s\n' 'Controller 00:00:00:00:00:00' '	Powered: yes' ;;
    'makoctl mode') printf '%s\n' default do-not-disturb ;;
    'makoctl list -j') echo '[{"id":2,"app_name":"a","summary":"s","body":"b"}]' ;;
    'makoctl history -j') echo '[{"id":1,"app_name":"a","summary":"s","body":"b"}]' ;;
    'busctl get-property '*) echo 's "balanced"' ;;
    'brightnessctl -m -c backlight') echo 'x,backlight,1,42%,2' ;;
    'wpctl get-volume '*) echo 'Volume: 0.40' ;;
    'pactl get-default-'*) echo name ;;
    'pactl -f json list '*) echo '[{"index":7,"name":"name","description":"d"}]' ;;
    *) exit 1 ;;
esac
EOF
chmod 0755 "$pl/bin/standin"
for p in nmcli bluetoothctl makoctl busctl brightnessctl wpctl pactl pgrep; do ln -s standin "$pl/bin/$p"; done
# poll MODE HANGS WANTED SCRIPT ARGUMENT...: the poll with the programs HANGS that never answer; 60 s is no limit of
# the scripts, only what tells a poll that ends from one that does not
poll() {
    local mode=$1 hangs=$2 wanted=$3 got rc=0 pid left='' said; shift 3
    said="$* with ${hangs:-no program} ${hangs:+$mode}"
    : >"$pl/pids"
    got=$(HANGS=$hangs MODE=$mode PIDS="$pl/pids" HOME="$pl/home" XDG_RUNTIME_DIR="$pl/run" PATH="$pl/bin:/usr/bin:/bin" \
        timeout -k 1 60 bash "$pl/home/.config/eww/scripts/$1" "${@:2}" </dev/null 2>/dev/null) || rc=$?
    for pid in $(<"$pl/pids"); do
        if ps -o stat= -p "$pid" 2>/dev/null | grep -qv Z; then left+=" $pid"; kill -KILL "$pid" 2>/dev/null || true; fi
    done
    if [[ $rc != 0 ]]; then no "$said: status $rc (124: it did not end)"
    elif [[ $got != "$wanted" ]]; then no "$said: printed [$got]"
    elif [[ -n $left ]]; then no "$said: processes left:$left"
    elif [[ -n $hangs && ! -s $pl/pids ]]; then no "$said: none was asked"
    else ok "$said: ${wanted:0:100}"; fi
}
qs_all='{"wifi":true,"ssid":"home","bt":true,"dnd":true,"night":false,"caffeine":false,"profile":"balanced","bright":42}'
qs_none='{"wifi":false,"ssid":"","bt":false,"dnd":false,"night":false,"caffeine":false,"profile":"unknown","bright":-1}'
devices='{"sinks":[{"id":7,"desc":"d","default":true}],"sources":[{"id":7,"desc":"d","default":true}]}'
poll '' '' "$qs_all" qs
poll '' '' '{"dnd":true,"count":1,"items":[{"id":1,"app":"a","summary":"s","body":"b"}]}' notifs
poll '' '' '{"vol":40,"muted":false}' audio sink
poll '' '' "$devices" audio devices
for m in mute deaf; do
    poll $m bluetoothctl "${qs_all/'"bt":true'/'"bt":false'}" qs
    poll $m 'nmcli bluetoothctl makoctl busctl brightnessctl' "$qs_none" qs
    poll $m makoctl '{"dnd":false,"count":0,"items":[]}' notifs
    poll $m wpctl '{"vol":0,"muted":true}' audio source
    poll $m pactl '{"sinks":[],"sources":[]}' audio devices
done

case_ quiet-openings
# the scripts that open a panel or the bars, copied together beside stand-ins; the widget program's records each opening
# and each writing of `game`, with the lock of dash when it is held at that moment, and ends the game (removes the mark)
# at the first writing when ENDS is set
qo="$tmp/qo"
mkdir -p "$qo"/{s,bin,home,run}
chmod 0700 "$qo/run"
cp "$RT_SCRIPTS"/{dash,popopen,screens} "$qo/s/"
for f in apps expose winpill; do printf '%s\n' '#!/bin/sh' ':' >"$qo/s/$f"; done
cat >"$qo/bin/swaymsg" <<'EOS'
#!/bin/sh
case "$*" in
    *get_outputs*) echo '[{"name":"DP-9","model":"m","active":true,"focused":true,"rect":{"width":1920,"height":1080}}]' ;;
esac
EOS
cat >"$qo/bin/eww" <<'EOS'
#!/bin/bash
[[ $1 == --no-daemonize ]] && shift
held=''; [[ ! -d $QO/run/ink-dash.lock.d ]] || held=' lock held'
case "$1 $2" in
    'ping '*) echo pong ;;
    'get '*) echo true ;;
    'open '*) [[ $2 == clock-big ]] || echo "open $2" >>"$QO/log"; echo "$2: $2" >>"$QO/open"; [[ $3 != --id ]] || echo "$4: $2" >>"$QO/open" ;;
    'close '*) : >"$QO/open" ;;
    'active-windows '*) cat "$QO/open" ;;
    'update game='*)
        echo "${2}$held" >>"$QO/log"; [[ -z $ENDS ]] || rm -f "$QO/run/ink-game-mode.quiet"
        # a stop of the script and of all that it runs: its group, which the caller of this caller (`timeout`) is in
        if [[ $ENDS == stopped && $2 == game=true ]]; then
            kill -TERM -- "-$(($(ps -o pgid= -p "$(($(ps -o ppid= -p "$PPID")))")))"
        fi ;;
esac
exit 0
EOS
chmod 0755 "$qo/bin/"* "$qo/s/"*
# qo_case WANTED MARK ENDS SCRIPT ARGUMENT...: MARK is `mark`, `none` or `link`; what was opened and written, in order
qo_case() {
    local wanted=$1 mark=$2 ends=$3 got; shift 3
    rm -rf "$qo/run/"* "$qo/target"; : >"$qo/open"; : >"$qo/log"
    case $mark in
        mark) : >"$qo/run/ink-game-mode.quiet" ;;
        link) : >"$qo/target"; ln -s "$qo/target" "$qo/run/ink-game-mode.quiet" ;;
    esac
    QO=$qo ENDS=$ends INK_POPOPEN_DETACHED=1 HOVER_MS=0 HOME="$qo/home" XDG_RUNTIME_DIR="$qo/run" PATH="$qo/bin:/usr/bin:/bin" \
        timeout 30 bash "$qo/s/$1" "${@:2}" </dev/null >/dev/null 2>&1 || true
    [[ $ends != stopped ]] || sleep 2      # what outlives the stop
    got=$(paste -sd, "$qo/log")
    if [[ $got == "$wanted" ]]; then ok "$* (mark: $mark${ends:+, the game ends meanwhile}): $got"
    else no "$* (mark: $mark${ends:+, the game ends meanwhile}): [$got], not [$wanted]"; fi
}
while IFS='|' read -r opens command; do
    # shellcheck disable=SC2086 # the words of the command
    {
        qo_case "$opens,game=true" mark '' $command
        qo_case "$opens" none '' $command
        qo_case "$opens" link '' $command
        qo_case "$opens,game=true,game=false" mark yes $command
    }
done <<<"open quick|popopen quick qs 0
open dashboard-wide|dash open dashboard
open launcher-wide|dash toggle launcher
open bar,open strip|screens apply"
qo_case "game=true,game=false" mark stopped screens quiet

case_ launch-applications
# launch beside a stand-in of each application, on a search path that holds nothing else but what launch itself needs:
# each writes its number, its session's, its arguments and its desktop's name, then waits until the test ends it. The
# test waits for a condition, never for a time
la="$tmp/la"
mkdir -p "$la/bin" "$la/run"
chmod 0700 "$la/run"
for f in stat setsid; do ln -s "$(command -v "$f")" "$la/bin/$f"; done
la_app() {
    # shellcheck disable=SC2016 # expanded by the stand-in
    printf '#!/bin/bash\n%s\n' 'read -r _ _ _ _ group session _ </proc/$$/stat
echo "$$ $group $session [${0##*/} $*] [${XDG_CURRENT_DESKTOP:-}]" >'"'$la/seen.tmp' && /usr/bin/mv '$la/seen.tmp' '$la/seen'
exec /usr/bin/sleep 60" >"$la/bin/$1"
    chmod 0755 "$la/bin/$1"
}
la_seen() { [[ -s $la/seen ]]; }
la_until() { local end=$((SECONDS + $1)); shift; until "$@"; do ((SECONDS >= end)) && return 1; sleep 0.1; done; }
# la_case WHAT LAUNCH'S-WORD WANTED: launch ends by itself while the application it started still runs, in its own session
la_case() {
    local rc=0 pid group session rest
    rm -f "$la/seen"
    PATH="$la/bin" XDG_RUNTIME_DIR="$la/run" XDG_CURRENT_DESKTOP=sway /usr/bin/timeout 8 /bin/bash "$LAUNCH" "$2" </dev/null >/dev/null 2>&1 || rc=$?
    la_until 10 la_seen || { no "$1: nothing was started (launch ended with $rc)"; return; }
    read -r pid group session rest <"$la/seen"
    if [[ $rc == 0 && $rest == "$3" && $pid == "$group" && $pid == "$session" ]] && kill -0 "$pid" 2>/dev/null; then
        ok "$1: launch ended, $rest still runs in a session of its own"
    else no "$1: launch ended with $rc (124: it had not ended after 8 s); started $rest, wanted $3; process $pid, group $group, session $session"; fi
    kill "$pid" 2>/dev/null || true
}
for f in flatpak alacritty thunar gnome-control-center; do la_app "$f"; done
la_case "the browser with no Firefox installed" browser "[flatpak run org.mozilla.firefox] [sway]"
la_app firefox
la_case "the browser" browser "[firefox ] [sway]"
la_case "the terminal" terminal "[alacritty ] [sway]"
la_case "the files" files "[thunar ] [sway]"
la_case "the settings" settings "[gnome-control-center ] [GNOME]"

case_ panic-keeps-its-watcher
# The recovery lists every process (ps -eo) and signals the orphaned scripts of eww: it runs here only inside a user and
# process namespace of its own (the first process is the case's own shell), where it can list and signal nothing else.
# Its folder is named like the session's (…/eww/scripts/), beside the real watcher and stand-ins of `screens` (records
# `apply`) and of an orphaned script of eww; the widget program and the window manager are stand-ins that record.
if unshare --user --map-current-user --pid --fork --mount-proc true 2>/dev/null; then
    pk="$tmp/pk"
    mkdir -p "$pk/eww/scripts" "$pk/bin"
    cp "$PANIC" "$pk/eww/scripts/panic"
    cp "$GUARD" "$pk/eww/scripts/ewwguard"
    printf '%s\n' '#!/bin/bash' "echo apply >>'$pk/screens.log'" >"$pk/eww/scripts/screens"
    printf '%s\n' '#!/bin/bash' 'exec sleep 60' >"$pk/eww/scripts/media"
    printf '%s\n' '#!/bin/bash' "'$pk/eww/scripts/ewwguard' & wait" >"$pk/eww/scripts/workspaces"
    # a stand-in of the session's dash: `dash toggle` runs `dash close`, which hands over to the recovery as the real one
    # does when eww does not answer (`exec panic`), then the toggle goes on
    cat >"$pk/eww/scripts/dash" <<'DASH'
#!/bin/bash
here=$(dirname "$(readlink -f "$0")")
case $1 in
    toggle) "$here/dash" close; echo 'toggle went on' >>"$AFTER" ;;
    close) exec "$here/panic" ;;
esac
DASH
    printf '%s\n' '#!/bin/sh' "echo \"\$*\" >>'$pk/eww.log'" >"$pk/bin/eww"
    printf '%s\n' '#!/bin/sh' "echo \"\$*\" >>'$pk/swaymsg.log'" >"$pk/bin/swaymsg"
    printf '%s\n' '#!/bin/sh' ':' >"$pk/bin/ss"
    chmod 0755 "$pk/eww/scripts/"* "$pk/bin/"*
    # the case, run as the first process of the namespace; prints one result line per assertion
    cat >"$pk/inner.sh" <<'INNER'
pk=$1 how=$2
export PATH="$pk/bin:/usr/bin:/bin" XDG_RUNTIME_DIR="$pk/run-$how" AFTER="$pk/after-$how"
mkdir -p "$XDG_RUNTIME_DIR/ink-dash.lock.d"
rm -f "$pk/screens.log" "$AFTER"
S="$pk/eww/scripts"
setsid -f "$S/media" </dev/null >/dev/null 2>&1          # an orphaned script of eww: its parent is the first process
if [[ $how == child ]]; then
    # its parent stands for the window manager: a shell whose command line does not name a script of eww
    G="$S/ewwguard" bash -c '"$G" & wait' </dev/null >/dev/null 2>"$pk/guard-$how.err" &
elif [[ $how == below ]]; then
    # its parent is an orphaned script of eww, which the recovery stops with what it started
    setsid -f "$S/workspaces" </dev/null >/dev/null 2>"$pk/guard-$how.err"
else
    setsid -f "$S/ewwguard" </dev/null >/dev/null 2>"$pk/guard-$how.err"
fi
for _ in $(seq 1 50); do g=$(pgrep -x ewwguard) && m=$(pgrep -f "$S/media") && break; sleep 0.1; done
gp=$(ps -o ppid= -p "$g" | tr -d ' ')
echo "parent $gp"
case $how in
    # the recovery started by another process than the watcher (the recovery key), the watcher an orphan, or the child of
    # one
    other | below) "$S/panic" </dev/null >/dev/null 2>&1 ;;
    # the recovery started at the end of a chain that an orphaned shell of eww began (a button's `sh -c` left when eww
    # was stopped): that shell, its `dash toggle`, then `dash close`, which becomes the recovery
    shell) setsid -f bash -c "\"$S/dash\" toggle; echo 'shell went on' >>'$AFTER'" </dev/null >/dev/null 2>&1 ;;
    # the recovery started by the watcher, on the launcher's mark
    *) : >"$XDG_RUNTIME_DIR/ink-eww-stuck" ;;
esac
for _ in $(seq 1 100); do [[ -s $pk/screens.log ]] && ! pgrep -x panic >/dev/null && break; sleep 0.1; done
if [[ $how == shell ]]; then
    for _ in $(seq 1 30); do [[ $(grep -c 'went on' "$AFTER" 2>/dev/null) == 2 ]] && break; sleep 0.1; done
    grep -qx 'toggle went on' "$AFTER" 2>/dev/null && echo "toggle went on" || echo "toggle stopped"
    grep -qx 'shell went on' "$AFTER" 2>/dev/null && echo "shell went on" || echo "shell stopped"
fi
sleep 0.5
alive() { [[ -n $(ps -o stat= -p "$1" 2>/dev/null | grep -v Z) ]]; }
alive "$g" && echo "watcher alive" || echo "watcher gone"
[[ -s $pk/screens.log ]] && echo "bar asked" || echo "bar not asked"
[[ -d $XDG_RUNTIME_DIR/ink-dash.lock.d ]] && echo "lock kept" || echo "lock removed"
alive "$m" && echo "orphan alive" || echo "orphan stopped"
if [[ $how == below ]]; then alive "$gp" && echo "parent alive" || echo "parent stopped"; fi
pgrep -x panic >/dev/null && echo "recovery running" || echo "recovery ended"
[[ -e $XDG_RUNTIME_DIR/ink-eww-stuck ]] && echo "mark kept" || echo "mark removed"
INNER
    for how in orphan child other shell below; do
        out=$(timeout 30 unshare --user --map-current-user --pid --fork --mount-proc bash "$pk/inner.sh" "$pk" "$how" 2>&1 || true)
        parent=$(sed -n 's/^parent \([0-9]*\)$/\1/p' <<<"$out")
        wants=("watcher alive" "bar asked" "lock removed" "orphan stopped" "recovery ended" "mark removed")
        case $how in
            orphan) what="a watcher whose parent is the first process" ;;
            child) what="a watcher whose parent is another process" ;;
            # finding L-b of the re-check T-16: the watcher kept by its name, and every ancestor of the recovery kept
            other) what="a recovery started by another process, the watcher an orphan" ;;
            shell) what="a recovery at the end of a chain an orphaned shell of eww began, the watcher an orphan"
                   wants+=("toggle went on" "shell went on") ;;
            # finding L-4 of the re-check T-20: a process to keep below one that is stopped with its descendants
            below) what="a watcher that is the child of an orphaned script of eww"; wants+=("parent stopped") ;;
        esac
        if [[ $how == child || $how == below ]]; then
            [[ $parent =~ ^[0-9]+$ && $parent != 1 ]] || no "$what: its parent is [$parent]"
        else
            [[ $parent == 1 ]] || no "$what: the watcher's parent is [$parent], not 1 (the case does not set up what it tests)"
        fi
        for want in "${wants[@]}"; do
            if grep -qx "$want" <<<"$out"; then ok "$what: $want"
            else no "$what: not [$want] ($(grep -v '^parent' <<<"$out" | tr '\n' ';'))"; fi
        done
    done
else
    no "no user and process namespace here: the case of the recovery cannot run"
fi

case_ dash-lock-runtime
# dash copied beside stand-ins of the scripts it starts (apps, screens, expose: they record), with stand-ins of the
# widget program (records; answers ping; lists the launcher; at each open and close, writes which of the lock folders
# named in DR_LOCKS exist) and of the window manager (one landscape output). The creations of the lock and of the file
# of its removal are watched with inotify in /tmp and in every folder the case names, while dash runs. (A creation in
# /tmp by another program at that moment, under the same name, would fail the case: none of the session's commands
# makes one any more.)
dr="$tmp/dr"
mkdir -p "$dr/s" "$dr/bin" "$dr/run" "$dr/run-shared" "$dr/cwd/relative/run"
chmod 0700 "$dr/run" "$dr/cwd/relative/run"
chmod 0777 "$dr/run-shared"
ln -s "$dr/run" "$dr/run-link"
cp "$DASH" "$dr/s/dash"
for f in apps screens expose; do printf '%s\n' '#!/bin/sh' "echo \"$f \$*\" >>'$dr/scripts.log'" >"$dr/s/$f"; done
cat >"$dr/bin/eww" <<EOF
#!/bin/bash
echo "\$*" >>'$dr/eww.log'
[[ \$1 == --no-daemonize ]] && shift
case \$1 in
    ping) echo pong ;;
    active-windows) echo 'launcher: launcher-wide' ;;
    open | close) { printf '%s:' "\$1"; for p in \${DR_LOCKS//:/ }; do [[ -d \$p ]] && printf ' %s' "\$p"; done; echo; } >>'$dr/locks.log' ;;
esac
exit 0
EOF
cat >"$dr/bin/swaymsg" <<EOF
#!/bin/sh
if [ "\$1 \$2" = "-t get_outputs" ]; then
    echo '[{"name":"HEADLESS-1","model":"h","active":true,"focused":true,"rect":{"x":0,"y":0,"width":1920,"height":1080}}]'
else
    echo "\$*" >>'$dr/swaymsg.log'
fi
EOF
chmod 0755 "$dr/s/"* "$dr/bin/"*
# creations of the lock (ink-dash.lock.d) and of the file of its removal (ink-dash.lock.reap) in the folders given, seen
# by inotify (IN_CREATE, IN_MOVED_TO) until the stop file appears: one path per line in the output file
cat >"$tmp/creates.py" <<'PY'
import ctypes, os, select, struct, sys
stop, out, ready, folders = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
libc = ctypes.CDLL(None, use_errno=True)
fd = libc.inotify_init1(0o4000)
watches = {}
for d in folders:
    w = libc.inotify_add_watch(fd, os.fsencode(d), 0x100 | 0x80)
    if w < 0:
        sys.exit(f"inotify on {d}: " + os.strerror(ctypes.get_errno()))
    watches[w] = d
open(ready, "w").close()
seen, last = [], False
while True:
    if select.select([fd], [], [], 0.1)[0]:
        data, i = os.read(fd, 65536), 0
        while i < len(data):
            w, mask, _, size = struct.unpack_from("iIII", data, i)
            name = data[i + 16:i + 16 + size].rstrip(b"\0").decode("utf-8", "replace")
            if name in ("ink-dash.lock.d", "ink-dash.lock.reap"):
                seen.append(os.path.join(watches.get(w, "?"), name))
            i += 16 + size
    elif last:
        break
    last = last or os.path.exists(stop)
with open(out, "w") as f:
    f.write("".join(p + "\n" for p in seen))
PY
DR_LOCKS="/tmp/ink-dash.lock.d:$dr/run/ink-dash.lock.d:$dr/run-shared/ink-dash.lock.d:$dr/cwd/relative/run/ink-dash.lock.d:$dr/cwd/ink-dash.lock.d:$dr/ink-dash.lock.d"
# a folder of another user that this user cannot write (the old fallback could not create the lock there either: what
# tells is that the command still does its work)
other_ro=""
for d in /var/empty /usr/share/empty /usr; do [[ -d $d && ! -O $d ]] && { other_ro=$d; break; }; done
# dash_in RUNTIME SUBCOMMAND...: the copy of dash run with that runtime folder (`-`: none), from $dr/cwd, while the
# creations are watched
dash_in() {
    local rt=$1 wp
    shift
    rm -f "$dr/eww.log" "$dr/locks.log" "$dr/w.stop" "$dr/w.ready" "$dr/w.out"
    python3 -I "$tmp/creates.py" "$dr/w.stop" "$dr/w.out" "$dr/w.ready" /tmp "$dr" "$dr/run" "$dr/run-shared" "$dr/cwd" \
        "$dr/cwd/relative/run" &
    wp=$!
    wait_for 5 test -e "$dr/w.ready" || no "the watch of creations did not start"
    if [[ $rt == - ]]; then
        (cd "$dr/cwd" && env -u XDG_RUNTIME_DIR PATH="$dr/bin:/usr/bin:/bin" DR_LOCKS="$DR_LOCKS" timeout 20 bash "$dr/s/dash" "$@" </dev/null >/dev/null 2>&1) || true
    else
        (cd "$dr/cwd" && PATH="$dr/bin:/usr/bin:/bin" XDG_RUNTIME_DIR="$rt" DR_LOCKS="$DR_LOCKS" timeout 20 bash "$dr/s/dash" "$@" </dev/null >/dev/null 2>&1) || true
    fi
    touch "$dr/w.stop"
    wait "$wp" || no "the watch of creations failed"
}
did_work() {   # did_work SUBCOMMAND: the eww command that subcommand exists for was asked
    case $1 in
        close) grep -qx 'close dashboard launcher expose' "$dr/eww.log" 2>/dev/null ;;
        open) grep -qx -- '--no-daemonize open launcher-wide --id launcher --arg mon=0' "$dr/eww.log" 2>/dev/null ;;
    esac
}
if [[ -e /tmp/ink-dash.lock.d || -L /tmp/ink-dash.lock.d ]]; then
    no "/tmp/ink-dash.lock.d exists already: the case cannot tell"
else
    for rt in - "" relative/run "$dr/run-link" "$dr/run-link/" "$dr/run-link/." "$dr/run/.." "$dr/run-shared" /tmp ${other_ro:+"$other_ro"}; do
        shown=${rt/#$dr/<case>}; [[ $rt == - ]] && shown="none"; [[ -z $rt ]] && shown="empty"
        for sub in close open; do
            if [[ $sub == open ]]; then dash_in "$rt" open launcher; else dash_in "$rt" close; fi
            why=()
            did_work "$sub" || why+=("the $sub was not asked")
            [[ -s $dr/w.out ]] && why+=("created: $(tr '\n' ' ' <"$dr/w.out")")
            grep -q ': ' "$dr/locks.log" 2>/dev/null && why+=("a lock was held: $(grep ': ' "$dr/locks.log" | head -n1)")
            [[ -e /tmp/ink-dash.lock.d || -e $dr/run/ink-dash.lock.d || -e $dr/ink-dash.lock.d ]] && why+=("a lock was left")
            if ((${#why[@]} == 0)); then ok "runtime folder $shown: dash $sub did its work, no lock created anywhere"
            else no "runtime folder $shown: dash $sub: $(IFS=';'; echo "${why[*]}")"; fi
        done
    done
    [[ -n $other_ro ]] || no "no folder of another user found here: that runtime folder was not tried"
    # the user's own folder, also written with a trailing slash: the lock is there while the close is asked, then released
    for rt in "$dr/run" "$dr/run/"; do
        dash_in "$rt" close
        if did_work close && [[ $(cat "$dr/locks.log" 2>/dev/null) == "close: $dr/run/ink-dash.lock.d" ]] \
            && [[ ! -e $dr/run/ink-dash.lock.d ]] && ! grep -qv "^$dr/run/ink-dash.lock.d\$" "$dr/w.out"; then
            ok "runtime folder ${rt/#$dr/<case>}: the lock held in it while the close was asked, then released"
        else
            no "runtime folder ${rt/#$dr/<case>}: locks [$(tr '\n' ';' <"$dr/locks.log" 2>/dev/null)], created [$(tr '\n' ' ' <"$dr/w.out")]"
        fi
    done
fi

case_ runtime-helper-copies
# every script of the session that keeps a file in the runtime folder carries the same text of its helpers, dash's; so
# does launch, which only asks whether there is a usable one (plan 0009 T-22). None of them, dash included, changes a
# helper outside that text (finding L-4 of the re-check T-20: a second definition after it was not seen): in the rest of
# the script no line defines, removes or aliases one of their names (what is not seen: a definition through eval or a
# sourced file)
rt_block() { sed -n '/^# ── the session.s runtime folder (feature 0009 R-53, R-54)/,/^# ── end of the session.s runtime folder ──$/p' "$1"; }
rt_ref=$(rt_block "$DASH")
if [[ -z $rt_ref ]]; then
    no "dash holds no copy of the runtime folder's helpers"
else
    for f in "$RT_SCRIPTS"/{panic,ewwguard,screens,winpill,expose,popopen,caffeine,wslayout,launch} "$RT_GAMEGUARD"; do
        if [[ $(rt_block "$f") == "$rt_ref" ]]; then ok "${f##*/}: the same helpers as dash"
        else no "${f##*/}: its runtime folder's helpers differ from dash's, or are missing"; fi
    done
    # rt_changed FILE: the lines outside the text that define (`name()`, `function name`), remove or alias a helper
    rt_names='(rt_[a-z_]+|in_runtime)'
    rt_changed() {
        sed '/^# ── the session.s runtime folder (feature 0009 R-53, R-54)/,/^# ── end of the session.s runtime folder ──$/d' "$1" |
            grep -vE '^[[:space:]]*#' |
            grep -nE "(^|[^A-Za-z0-9_])${rt_names}[[:space:]]*\([[:space:]]*\)|(^|[^A-Za-z0-9_])(function|unset|alias|declare|typeset|local)[[:space:]].*${rt_names}([^A-Za-z0-9_]|\$)"
    }
    for f in "$DASH" "$RT_SCRIPTS"/{panic,ewwguard,screens,winpill,expose,popopen,caffeine,wslayout,launch} "$RT_GAMEGUARD"; do
        if out=$(rt_changed "$f"); then no "${f##*/}: a helper changed outside their text: $out"
        else ok "${f##*/}: no helper changed outside their text"; fi
    done
    # the search itself, on what it must find
    # shellcheck disable=SC2016 # lines of a script, not run here
    for line in 'rt_usable() { [[ -n $1 ]]; }' 'if true; then rt_enter () { :; }; fi' 'function rt_private { :; }' \
                'in_runtime() { "$@"; }' 'unset -f rt_usable' 'shopt -s expand_aliases; alias rt_usable=true'; do
        { cat "$DASH"; printf '%s\n' "$line"; } >"$tmp/redefined"
        if rt_changed "$tmp/redefined" >/dev/null; then ok "seen: $line"; else no "not seen: $line"; fi
    done
fi

case_ rt-open-restores
# rt_open (its text in dash) goes back to the folder it was called in and leaves the mask as it was, whether it opened
# the file or not (finding L-4 of the re-check T-20); and what it opened is the runtime folder's file, private
ro="$tmp/ro"
mkdir -p "$ro/run" "$ro/shared" "$ro/cwd"
chmod 0700 "$ro/run"; chmod 0777 "$ro/shared"
ln -s "$ro/target" "$ro/run/ink-link"
for spec in "8 $ro/run ink-a opened" "9 $ro/run ink-b opened" "9 $ro/run ink-link refused" "8 $ro/shared ink-c refused" \
            "9 $ro/none ink-d refused"; do
    read -r fd rt name want <<<"$spec"
    # shellcheck disable=SC2016 # expanded by the shell that runs the helpers
    got=$(cd "$ro/cwd" && XDG_RUNTIME_DIR="$rt" bash -c 'umask 027; eval "$1"; if rt_open "$2" "$3"; then r=opened; else r=refused; fi
        echo "$r $PWD $(pwd -P) $(umask)"; [[ $r == refused ]] || readlink "/proc/$$/fd/$2"' _ "$(rt_block "$DASH")" "$fd" "$name")
    expected="$want $ro/cwd $(cd "$ro/cwd" && pwd -P) 0027"
    [[ $want == refused ]] || expected+=$'\n'"$(cd "$rt" && pwd -P)/$name"
    if [[ $got == "$expected" ]] && { [[ $want == refused ]] || [[ $(stat -c %a "$rt/$name") == 600 ]]; } && [[ ! -e $ro/target ]]; then
        ok "rt_open $fd $name in ${rt#"$ro"/}: $want, back in the folder it was called in, the mask as it was"
    else no "rt_open $fd $name in ${rt#"$ro"/}: [$got], not [$expected]"; fi
done

case_ runtime-files
# feature 0009 R-54: each file the session's commands keep to coordinate among themselves is created only in the runtime
# folder; with no runtime folder, an empty or relative one, a link (also with a trailing slash or a last part `.`), a
# last part `..`, a folder its group or others can write, /tmp and a folder of another user, each command still does its
# work, and creates, writes, renames or removes no such file anywhere: events on names starting with `ink-` are watched
# with inotify in /tmp, in the case's folders and in the user's own folder (which the link names) while each command
# runs. Each such place is first given a forged copy of every file the command uses (`forged`, the user's own and
# private), so that a command that took the place for its runtime folder would write, rename, read or remove it. With
# the user's own folder, the files are created there, private, and the forged copies the command removes are gone.
# Every command runs in a user, mount and process namespace of its own with a private /tmp (nothing is created in the
# machine's /tmp), with stand-ins of the window manager, of the widget program, of pkill and systemd-inhibit, and of the
# scripts each one starts. RT_SCRIPTS=<folder> and RT_GAMEGUARD=<file> run the case with other copies of the scripts.
if unshare --user --map-root-user --mount --pid --fork --mount-proc true 2>/dev/null; then
    rf="$tmp/rf"
    mkdir -p "$rf"/{bin,home,log,cwd/relative/run,run,run-shared,run-group} "$rf"/{s,w,g,p,o,c,l,gg}
    chmod 0700 "$rf/run" "$rf/cwd/relative/run"
    chmod 0777 "$rf/run-shared"
    chmod 0770 "$rf/run-group"
    ln -s "$rf/run" "$rf/run-link"
    cp "$RT_SCRIPTS/screens" "$rf/s/"; cp "$RT_SCRIPTS/winpill" "$rf/w/"; cp "$RT_SCRIPTS/ewwguard" "$rf/g/"
    cp "$RT_SCRIPTS/panic" "$rf/p/"; cp "$RT_SCRIPTS/popopen" "$rf/o/"; cp "$RT_SCRIPTS/caffeine" "$rf/c/"
    cp "$RT_SCRIPTS/wslayout" "$rf/l/"; cp "$RT_GAMEGUARD" "$rf/gg/ink-gameguard"
    # the scripts each one starts: recorders (the window pill's screens answers `map` with one monitor)
    for f in s/apps s/winpill g/panic p/screens; do
        printf '%s\n' '#!/bin/sh' "echo \"\$*\" >>\"\$LOGS/${f#*/}\"" >"$rf/$f"
    done
    cat >"$rf/w/screens" <<'EOF'
#!/bin/sh
echo "$*" >>"$LOGS/screens"
[ "$1" = map ] && echo "HEADLESS-1 0"
exit 0
EOF
    cat >"$rf/bin/eww" <<'EOF'
#!/bin/sh
echo "$*" >>"$LOGS/eww"
case $1 in
    ping) echo pong ;;
    get) echo true ;;
esac
exit 0
EOF
    cat >"$rf/bin/swaymsg" <<'EOF'
#!/bin/sh
case "$1 $2" in
    "-t get_outputs") echo '[{"name":"HEADLESS-1","model":"h","active":true,"focused":true,"rect":{"x":0,"y":0,"width":1920,"height":1080}}]' ;;
    "-t get_workspaces") echo '[{"num":1,"output":"HEADLESS-1","visible":true,"focused":true,"rect":{"x":12,"y":12,"width":1896,"height":1000}}]' ;;
    "-t get_binding_state") echo '{"name":"default"}' ;;
    "-t get_tree") echo '{"nodes":[{"type":"output","name":"HEADLESS-1","rect":{"x":0,"y":0},"nodes":[{"type":"workspace","layout":"splith","nodes":[{"type":"con","layout":"tabbed","rect":{"x":10,"y":40},"nodes":[{"type":"con","pid":5,"focused":true,"name":"T","app_id":"a","fullscreen_mode":0,"deco_rect":{"x":0,"y":0,"width":400,"height":26},"rect":{"x":10,"y":66},"nodes":[]}]}]}]}]}' ;;
    "-t subscribe") echo "$*" >>"$LOGS/swaymsg"; exec sleep 30 ;;
    *) echo "$*" >>"$LOGS/swaymsg" ;;
esac
EOF
    for f in pkill systemd-inhibit ss; do printf '%s\n' '#!/bin/sh' "echo \"\$*\" >>\"\$LOGS/$f\"" >"$rf/bin/$f"; done
    chmod 0755 "$rf/bin/"* "$rf"/{s,w,g,p,o,c,l,gg}/*
    # events (created, written, moved in or out, removed) on names starting with `ink-` in the folders given, until the
    # stop file appears: one line per event, its kind and its path
    cat >"$rf/watch.py" <<'PY'
import ctypes, os, select, struct, sys
stop, ready, out, folders = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
KINDS = {0x100: "created", 0x80: "moved in", 0x200: "removed", 0x40: "moved out", 0x8: "written", 0x400: "watched folder removed"}
libc = ctypes.CDLL(None, use_errno=True)
fd = libc.inotify_init1(0o4000)
watches = {}
for d in folders:
    w = libc.inotify_add_watch(fd, os.fsencode(d), sum(KINDS))
    if w < 0:
        sys.exit(f"inotify on {d}: " + os.strerror(ctypes.get_errno()))
    watches[w] = d
open(ready, "w").close()
seen, last = [], False
while True:
    if select.select([fd], [], [], 0.05)[0]:
        data, i = os.read(fd, 65536), 0
        while i < len(data):
            w, mask, _, size = struct.unpack_from("iIII", data, i)
            name = data[i + 16:i + 16 + size].rstrip(b"\0").decode("utf-8", "replace")
            if name.startswith("ink-"):
                kinds = ",".join(k for bit, k in KINDS.items() if mask & bit)
                seen.append(f"{kinds} {os.path.join(watches.get(w, '?'), name)}")
            i += 16 + size
    elif last:
        break
    last = last or os.path.exists(stop)
with open(out, "w") as f:
    f.write("".join(s + "\n" for s in seen))
PY
    # the case for one runtime folder, run as the first process of the namespaces: one line per command
    cat >"$rf/inner.sh" <<'INNER'
rf=$1 rt=$2 kind=$3
# each command's leftovers are stopped with `kill -9 -1`, which must reach only this namespace's processes
[[ $$ == 1 ]] || { echo "setup: not the first process of a process namespace"; exit 0; }
# a private /tmp; the case's folder, when it lies under /tmp, is opened first and bound back at the same path in it
exec 7<"$rf"
mount -t tmpfs -o size=16m,mode=1777 tmpfs /tmp || { echo "setup: no private /tmp"; exit 0; }
if [[ ! -d $rf ]]; then
    # (not canonicalised: the link's path names the empty folder now, its descriptor the case's)
    mkdir -p "$rf" && mount --no-canonicalize --bind /proc/self/fd/7 "$rf" \
        || { echo "setup: the case's folder is not reachable"; exit 0; }
fi
exec 7<&-
export HOME="$rf/home" PATH="$rf/bin:/usr/bin:/bin" LOGS="$rf/log" INK_POPOPEN_DETACHED=1 HOVER_MS=0
if [[ $rt == - ]]; then unset XDG_RUNTIME_DIR; else export XDG_RUNTIME_DIR="$rt"; fi
places=(/tmp "$rf" "$rf/cwd" "$rf/cwd/relative/run" "$rf/run" "$rf/run-shared" "$rf/run-group")
# the places a command must leave alone: all of them, or all but the user's own folder when it is the runtime folder
forged=(/tmp "$rf" "$rf/cwd" "$rf/cwd/relative/run" "$rf/run-shared" "$rf/run-group")
[[ $kind == good ]] || forged+=("$rf/run")
# entry NAME TIMEOUT 'USED' 'IN_RUN' 'GONE' WORK COMMAND...: USED are the files the command uses (forged in every place
# it must leave alone), IN_RUN those it must leave in the runtime folder, GONE those it must remove from it (forged there
# first); WORK is the function that tells whether the command did its work
entry() {
    local name=$1 t=$2 used=$3 in_run=$4 gone=$5 work=$6 why=() p f m
    shift 6
    rm -rf "$LOGS" "$rf"/w.*; mkdir -p "$LOGS"
    for p in "${forged[@]}"; do for f in $used; do
        if [[ $f == *.d ]]; then mkdir -m 0700 "$p/$f"; else echo forged >"$p/$f"; chmod 0600 "$p/$f"; fi
    done; done
    if [[ $kind == good ]]; then for f in $gone; do
        if [[ $f == *.d ]]; then mkdir -m 0700 "$rf/run/$f"; else : >"$rf/run/$f"; chmod 0600 "$rf/run/$f"; fi
    done; fi
    python3 -I "$rf/watch.py" "$rf/w.stop" "$rf/w.ready" "$rf/w.out" "${places[@]}" &
    local wp=$!
    for _ in $(seq 1 100); do [[ -e $rf/w.ready ]] && break; sleep 0.02; done
    (cd "$rf/cwd" && timeout "$t" "$@" </dev/null >"$LOGS/out" 2>"$LOGS/err"); rc=$?
    sleep 0.2
    touch "$rf/w.stop"; wait "$wp"
    kill -9 -1 2>/dev/null; sleep 0.1
    # what happened elsewhere than in the runtime folder
    if [[ $kind == good ]]; then m=$(grep -v " $rf/run/ink-[^/]*\$" "$rf/w.out"); else m=$(cat "$rf/w.out"); fi
    [[ -n $m ]] && why+=("touched elsewhere: $(tr '\n' ';' <<<"$m")")
    for p in "${forged[@]}"; do for f in $used; do
        [[ -e $p/$f && ! -L $p/$f ]] || why+=("the forged $p/$f is gone")
    done; done
    "$work" || why+=("did not do its work (status $rc; $(tail -c 300 "$LOGS/err" | tr '\n' ' '))")
    if [[ $kind == good ]]; then
        for f in $in_run; do
            if [[ ! -e $rf/run/$f ]]; then why+=("$f not in the runtime folder")
            else
                m=$(stat -c %a "$rf/run/$f"); [[ $m == 600 || $m == 700 ]] || why+=("$f in the runtime folder has mode $m")
            fi
        done
        for f in $gone; do [[ -e $rf/run/$f ]] && why+=("$f left in the runtime folder"); done
    fi
    for p in "${places[@]}"; do rm -rf "$p"/ink-*; done
    if ((${#why[@]} == 0)); then echo "$name: ok"; else echo "$name: $(IFS=';'; echo "${why[*]}")"; fi
}
w_screens() { grep -q '^--no-daemonize open bar --id bar-0 ' "$LOGS/eww" 2>/dev/null; }
w_pill() { grep -q '^--no-daemonize open winpill-r ' "$LOGS/eww" 2>/dev/null; }
w_hide() { grep -qx 'close winpill-l winpill-r' "$LOGS/eww" 2>/dev/null; }
w_guard() {   # it watched until it was stopped, and recovered from the mark only when the mark was in the runtime folder
    [[ $rc == 124 ]] || return 1
    if [[ $kind == good ]]; then [[ -e $LOGS/panic ]]; else [[ ! -e $LOGS/panic ]]; fi
}
w_game() { [[ $rc == 124 ]] && grep -q -- '-t subscribe' "$LOGS/swaymsg" 2>/dev/null; }
w_pop() { grep -qx -- '--no-daemonize open win --arg mon=0' "$LOGS/eww" 2>/dev/null; }
w_caffeine_on() {   # swayidle restarted; the mode is on only where it can be kept
    grep -qx -- '-x swayidle' "$LOGS/pkill" 2>/dev/null || return 1
    if [[ $kind == good ]]; then [[ $(cat "$LOGS/out") == true ]]; else [[ $(cat "$LOGS/out") == false ]]; fi
}
w_caffeine_off() { grep -qx -- '-x swayidle' "$LOGS/pkill" 2>/dev/null && [[ $(cat "$LOGS/out") == false ]]; }
w_ptr_at() { [[ $rc == 0 ]] && { [[ $kind != good ]] || [[ $(cat "$rf/run/ink-ptr" 2>/dev/null) == "3 4" ]]; }; }
w_pointer() { grep -q '^--no-daemonize open ptrprobe --arg mon=0' "$LOGS/eww" 2>/dev/null && ! grep -q forged "$LOGS/out"; }
w_panic() { grep -qx -- '-q mode default' "$LOGS/swaymsg" 2>/dev/null && grep -qx apply "$LOGS/screens" 2>/dev/null; }
entry "screens apply" 10 'ink-screens.lock ink-screens.sig ink-eww-monitors ink-eww-monitors.lock' \
    'ink-screens.lock ink-screens.sig ink-eww-monitors ink-eww-monitors.lock' '' w_screens bash "$rf/s/screens" apply
entry "winpill show" 10 'ink-winpill.lock ink-winpill.last' 'ink-winpill.lock ink-winpill.last' '' w_pill \
    bash "$rf/w/winpill" show
entry "winpill hide" 10 'ink-winpill.last' '' 'ink-winpill.last' w_hide bash "$rf/w/winpill" hide
entry "winpill watch" 1.2 'ink-winpill.watch ink-winpill.lock ink-winpill.last' 'ink-winpill.watch ink-winpill.lock' '' \
    w_pill bash "$rf/w/winpill" watch
entry "ewwguard" 2.0 'ink-ewwguard.lock ink-eww-stuck' 'ink-ewwguard.lock' 'ink-eww-stuck' w_guard bash "$rf/g/ewwguard"
entry "ink-gameguard watch" 1.0 'ink-gameguard.lock' 'ink-gameguard.lock' '' w_game bash "$rf/gg/ink-gameguard" watch
entry "popopen" 10 'ink-popopen-rf' 'ink-popopen-rf' '' w_pop bash "$rf/o/popopen" win rf 0
entry "caffeine on, then status" 10 'ink-caffeine' 'ink-caffeine' '' w_caffeine_on \
    bash -c '"$1" on >/dev/null; "$1" status' _ "$rf/c/caffeine"
entry "caffeine off, then status" 10 'ink-caffeine' '' 'ink-caffeine' w_caffeine_off \
    bash -c '"$1" off >/dev/null; "$1" status' _ "$rf/c/caffeine"
entry "wslayout ptr-at" 10 'ink-ptr' 'ink-ptr' '' w_ptr_at bash "$rf/l/wslayout" ptr-at 3 4
entry "wslayout pointer" 10 'ink-ptr' '' 'ink-ptr' w_pointer bash "$rf/l/wslayout" pointer HEADLESS-1 0
entry "panic" 10 'ink-dash.lock.d' '' 'ink-dash.lock.d' w_panic bash "$rf/p/panic"
INNER
    other_ro=""
    for d in /var/empty /usr/share/empty /usr; do [[ -d $d && ! -O $d ]] && { other_ro=$d; break; }; done
    for rt in - "" relative/run "$rf/run-link" "$rf/run-link/" "$rf/run-link/." "$rf/run/.." "$rf/run-shared" \
        "$rf/run-group" /tmp ${other_ro:+"$other_ro"} "$rf/run"; do
        shown=${rt/#$rf/<case>}; [[ $rt == - ]] && shown="none"; [[ -z $rt ]] && shown="empty"
        kind=bad; [[ $rt == "$rf/run" ]] && kind=good
        out=$(timeout 120 unshare --user --map-root-user --mount --pid --fork --mount-proc bash "$rf/inner.sh" "$rf" "$rt" "$kind" 2>&1 || true)
        [[ -n $out ]] || no "runtime folder $shown: the case gave no result"
        while IFS= read -r line; do
            case $line in
                *": ok") ok "runtime folder $shown: ${line%: ok}: did its work, its files only where they belong" ;;
                *) no "runtime folder $shown: $line" ;;
            esac
        done <<<"$out"
    done
    [[ -n $other_ro ]] || no "no folder of another user found here: that runtime folder was not tried"
else
    no "user, mount and process namespaces are not available here: the case cannot run"
fi

case_ recovery-upright
# The real recovery (panic) and the real screens script, copied into a folder named like the session's, with stand-ins of
# the window manager (its outputs from a file; it records the rest), of the launcher's script for `dock-sync` (records)
# and of the widget program (eww and eww-wayland: it keeps the windows opened and closed by id in a file, answers ping,
# and `kill` closes them all). The recovery lists and signals processes: it runs only inside a user and process namespace
# of its own, as in panic-keeps-its-watcher. After it, the launcher is listed again and closed by the launcher's script's
# own close (close_dash, loaded from $APPS): whether that close leaves the mark that would make the guard recover again.
if unshare --user --map-current-user --pid --fork --mount-proc true 2>/dev/null; then
    ru="$tmp/ru"
    mkdir -p "$ru/eww/scripts" "$ru/bin"
    cp "$PANIC" "$ru/eww/scripts/panic"
    cp "$SCREENS" "$ru/eww/scripts/screens"
    printf '%s\n' '#!/bin/sh' "echo \"apps \$*\" >>'$ru/apps.log'" >"$ru/eww/scripts/apps"
    cat >"$ru/bin/eww" <<'EOF'
#!/bin/bash
echo "$*" >>"$EWW_LOG"
touch "$STATE"
[[ $1 == --no-daemonize ]] && shift
case $1 in
    ping) echo pong ;;
    kill) : >"$STATE" ;;
    open) win=$2 id=$2; shift 2
          while (($#)); do [[ $1 == --id ]] && { id=$2; shift; }; shift; done
          echo "$id: $win" >>"$STATE" ;;
    close) shift
           awk -F': ' -v ids=" $* " 'index(ids, " " $1 " ") == 0' "$STATE" >"$STATE.tmp" && mv "$STATE.tmp" "$STATE" ;;
    active-windows) cat "$STATE" ;;
esac
exit 0
EOF
    cp "$ru/bin/eww" "$ru/bin/eww-wayland"
    cat >"$ru/bin/swaymsg" <<'EOF'
#!/bin/sh
if [ "$1 $2" = "-t get_outputs" ]; then cat "$OUTPUTS"; else echo "$*" >>"$EWW_LOG.sway"; fi
EOF
    chmod 0755 "$ru/eww/scripts/"* "$ru/bin/"*
    out_json() { printf '{"name":"%s","model":"h","active":true,"focused":%s,"rect":{"x":0,"y":0,"width":%s,"height":%s}}' "$@"; }
    echo "[$(out_json HEADLESS-1 true 1080 1920)]" >"$ru/outputs-upright.json"
    echo "[$(out_json HEADLESS-1 true 1920 1080)]" >"$ru/outputs-landscape.json"
    echo "[$(out_json HEADLESS-1 true 1920 1080),$(out_json HEADLESS-2 false 1080 1920)]" >"$ru/outputs-both.json"
    cat >"$ru/inner.sh" <<'INNER'
ru=$1 layout=$2 apps=$3
export PATH="$ru/bin:/usr/bin:/bin" XDG_RUNTIME_DIR="$ru/run-$layout" STATE="$ru/state-$layout" \
    EWW_LOG="$ru/eww-$layout.log" OUTPUTS="$ru/outputs-$layout.json"
mkdir -p "$XDG_RUNTIME_DIR"
chmod 0700 "$XDG_RUNTIME_DIR"
# what the recovery finds: the launcher left open, the layout gone
echo 'launcher: launcher-long' >"$STATE"
"$ru/eww/scripts/panic" </dev/null >/dev/null 2>&1
echo "after the recovery: $(tr '\n' ';' <"$STATE")"
echo 'launcher: launcher-long' >>"$STATE"
python3 -I - "$apps" <<'PY'
import importlib.machinery, importlib.util, os, sys, time
sys.dont_write_bytecode = True     # nothing written beside the script
loader = importlib.machinery.SourceFileLoader("apps_under_test", sys.argv[1])
spec = importlib.util.spec_from_loader("apps_under_test", loader)
mod = importlib.util.module_from_spec(spec)
loader.exec_module(mod)
t0 = time.monotonic()
mod.close_dash()
mark = os.path.lexists(os.path.join(os.environ["XDG_RUNTIME_DIR"], "ink-eww-stuck"))
print("close: " + ("mark left" if mark else "no mark") + f" after {time.monotonic() - t0:.1f} s")
PY
echo "after the close: $(tr '\n' ';' <"$STATE")"
INNER
    for layout in upright landscape both; do
        out=$(timeout 60 unshare --user --map-current-user --pid --fork --mount-proc bash "$ru/inner.sh" "$ru" "$layout" "$APPS" 2>&1 || true)
        after=$(sed -n 's/^after the recovery: //p' <<<"$out")
        case $layout in
            upright) want='dock-0: dock;clock-0: clock-big;wsd-0: ws-dock;' what="screens all upright" ;;
            landscape) want='bar-0: bar;strip-0: strip;' what="a landscape screen" ;;
            both) want='bar-0: bar;strip-0: strip;dock-1: dock;clock-1: clock-big;wsd-1: ws-dock;' what="a landscape and an upright screen" ;;
        esac
        if [[ $after == "$want" ]]; then ok "$what: the recovery shows the layout the screens ask ($after)"
        else no "$what: after the recovery eww holds [$after], not [$want] ($(tr '\n' '|' <<<"$out"))"; fi
        if grep -q '^close: no mark' <<<"$out" && [[ $(sed -n 's/^after the close: //p' <<<"$out") == "$want" ]]; then
            ok "$what: the launcher's next close is carried out, no mark, no second recovery ($(sed -n 's/^close: //p' <<<"$out"))"
        else
            no "$what: the launcher's next close: [$(sed -n 's/^close: //p' <<<"$out")], eww then holds [$(sed -n 's/^after the close: //p' <<<"$out")]"
        fi
    done
else
    no "no user and process namespace here: the case of the recovery cannot run"
fi

echo
if ((failures)); then
    echo "test-session-scripts: $failures assertion(s) failed"
    exit 1
fi
echo "test-session-scripts: every assertion passed"
