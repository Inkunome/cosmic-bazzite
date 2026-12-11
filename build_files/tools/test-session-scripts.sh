#!/usr/bin/env bash
# Tests of small behaviours of the session's scripts, each run with stand-ins for the programs it calls (no window
# manager, no widget program, no desktop): every stand-in is a recorder on a search path of its own, in a temporary
# directory, so nothing outside that directory is read, changed or signalled.
#
#   bash build_files/tools/test-session-scripts.sh      prints one line per assertion, exits 1 when any fails
#
# Cases:
#   scratch-initial   the dock's strip draws the initial of a minimised window through a label, which reads backslash
#                     sequences: ink-scratch writes each backslash of it twice, as the launcher's labels do (feature
#                     0009 R-22), since the window's application id is text the session did not write
#   winpill-cleanup   when the title-bar buttons' watcher ends before it has started its event loop, its cleanup signals
#                     nothing by parent (an empty value once became `pkill -P 0`, every process whose parent is 0, the
#                     first process of a namespace among them); once the loop runs, it stops the loop's children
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
# the window manager's tree: four minimised windows whose application ids begin with a backslash, a letter after a
# backslash, a quote and a plain letter (the class of an X11 window stands for a missing application id)
cat >"$bin/swaymsg" <<'EOF'
#!/bin/sh
[ "$1 $2" = "-t get_tree" ] || exit 1
cat <<'TREE'
{"nodes":[{"name":"__i3","nodes":[{"name":"__i3_scratch","floating_nodes":[
 {"id":11,"name":"one","app_id":"\\nfoo"},
 {"id":12,"name":"two","app_id":null,"window_properties":{"class":"\\\\u{41}"}},
 {"id":13,"name":"three","app_id":"\"q"},
 {"id":14,"name":"four","app_id":"zed"}]}]}]}
TREE
EOF
chmod 0755 "$bin/swaymsg"
if out=$(PATH="$bin:/usr/bin:/bin" bash "$SCRATCH" list); then
    want='["\\\\","\\\\","\"","Z"]'
    got=$(jq -c '[.[].initial]' <<<"$out")
    if [[ $got == "$want" ]]; then ok "each backslash of an initial is written twice, nothing else changes ($got)"
    else no "the initials are $got, not $want"; fi
    got=$(jq -c '[.[].name]' <<<"$out")
    if [[ $got == '["one","two","three","four"]' ]]; then ok "the names, drawn by tooltips, are unchanged"
    else no "the names are $got"; fi
else
    no "ink-scratch list failed"
fi

case_ winpill-cleanup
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

echo
if ((failures)); then
    echo "test-session-scripts: $failures assertion(s) failed"
    exit 1
fi
echo "test-session-scripts: every assertion passed"
