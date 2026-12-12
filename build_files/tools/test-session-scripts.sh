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
#   winpill-cleanup   (feature 0009 R-48) the title-bar buttons' watcher signals the children of a process only when the
#                     number it holds is ASCII digits and greater than zero: its cleanup function, taken from the script,
#                     is run with each kind of value, as the number of the event loop and as that of the poll loop; and
#                     the watcher itself, ended before and after its event loop
#                     started (an empty value once became `pkill -P 0`, every process whose parent is 0)
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(cd "$here/../.." && pwd)
SCRATCH="$root/build_files/system_files/usr/bin/ink-scratch"
WINPILL="$root/build_files/system_files/etc/skel/.config/eww/scripts/winpill"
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
    { grep -E '^open winpill-(l|r) ' "$tmp/pill.log" 2>/dev/null || true; } | cut -d' ' -f1-2,5-6 | tr '\n' ';'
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

echo
if ((failures)); then
    echo "test-session-scripts: $failures assertion(s) failed"
    exit 1
fi
echo "test-session-scripts: every assertion passed"
