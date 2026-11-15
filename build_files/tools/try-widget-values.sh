#!/usr/bin/env bash
# The widget program's command runner against hostile text (feature 0009, R-39). A small widget configuration of its
# own: one window holding an `input` whose :onaccept runs a recorder. Each payload is pasted into the field and Return
# is pressed; the recorder writes what it received. A payload that makes a shell run its `touch` creates a marker file.
#
#   try-widget-values.sh [--eww PATH] [--old-form | --expect-empty]
#
#   (default)        the command is written for the patched build, `<recorder> "$1"`: every payload must arrive
#                    exactly as pasted, a newline and 65,534 characters included, and no marker file may appear
#   --old-form       the command is written the old way, `<recorder> '{}'`, as the widget files did for the packaged
#                    build: with the packaged build this is expected to FAIL (a marker file appears)
#   --expect-empty   the command is written for the patched build, and every value must arrive EMPTY with no marker
#                    file: what an unpatched build does with such a command (the text is never run, only lost)
#
#   --eww PATH       the eww binary to try (default: `eww` on the search path); it is used for its daemon and client
#
# Needs a Wayland session in which no eww daemon runs: it refuses to start otherwise, so that it never adds a second
# daemon beside a desktop's own. Run it in a nested or headless compositor, never on a desktop in use. Needs wl-copy
# (wl-clipboard), wtype and ss. Exit status 0 when every payload passed, 1 otherwise, 2 when it cannot run.
set -euo pipefail

eww=eww
mode=exact
while (($#)); do
    case $1 in
        --eww) eww=${2:?--eww needs a path}; shift 2 ;;
        --old-form) mode=old; shift ;;
        --expect-empty) mode=empty; shift ;;
        *) echo "usage: try-widget-values.sh [--eww PATH] [--old-form | --expect-empty]" >&2; exit 2 ;;
    esac
done

cannot() { echo "try-widget-values: $*" >&2; exit 2; }
[[ -n ${WAYLAND_DISPLAY:-} ]] || cannot "no Wayland session (WAYLAND_DISPLAY is not set)"
for t in wl-copy wtype ss; do command -v "$t" >/dev/null || cannot "$t not found"; done
eww=$(command -v "$eww") || cannot "no eww binary"
if ss -xlH 2>/dev/null | grep -q 'eww-server_'; then
    cannot "an eww daemon already runs here; this test never starts a second one (use a nested or headless compositor)"
fi

dir=$(mktemp -d "${TMPDIR:-/tmp}/try-widget-values.XXXXXX")
cfg="$dir/config"
mkdir "$cfg"
cleanup() {
    timeout 5 "$eww" -c "$cfg" kill >/dev/null 2>&1 || true
    wl-copy --clear >/dev/null 2>&1 || true
    rm -rf "$dir"
}
trap cleanup EXIT

# the recorder: what it received, as is, written in one rename
cat >"$dir/rec" <<EOF
#!/bin/sh
printf '%s' "\$1" >"$dir/got.tmp" && mv "$dir/got.tmp" "$dir/got"
EOF
chmod 0755 "$dir/rec"

case $mode in
    old) command="\"$dir/rec '{}'\"" ;;
    *) command="'$dir/rec \"\$1\"'" ;;
esac
: >"$cfg/eww.scss"
cat >"$cfg/eww.yuck" <<EOF
(defwindow probe
  :monitor 0
  :geometry (geometry :x "0px" :y "0px" :width "800px" :height "40px" :anchor "center")
  :stacking "overlay"
  :focusable true
  (input :timeout "5s" :onaccept $command))
EOF

echo "eww: $eww ($("$eww" --version 2>&1 | head -n1))"
echo "mode: $mode; command attribute: $command"
"$eww" -c "$cfg" daemon >/dev/null 2>&1
for _ in $(seq 1 50); do "$eww" -c "$cfg" ping >/dev/null 2>&1 && break; sleep 0.1; done
"$eww" -c "$cfg" open probe >/dev/null
sleep 1

# typing in a fresh compositor: the first key of a wtype run can be lost, and so can a last key that prints nothing,
# hence the leading Shift and the trailing End (End only moves the cursor)
keys() { wtype -d 20 -k Shift_L -s 100 "$@" -s 150 -k End; sleep 0.2; }

payloads=()
names=()
add() { names+=("$1"); payloads+=("$2"); }
# the marker file of a payload: it appears only if a shell runs that payload's `touch`
mark() { printf '%s' "$dir/marker-$1"; }

add "single-quote break-out" "x'; touch $(mark 1); '"
add "double-quote break-out" "\"; touch $(mark 2); \""
add "command substitution" "\$(touch $(mark 3))"
add "backquotes" "\`touch $(mark 4)\`"
add "semicolon" "; touch $(mark 5) #"
add "placeholders in the text" "a{0}b{}c{1}d"
add "the placeholder {}" "{}"
add "the placeholder {0}" "{0}"
add "parameter expansion" "\${X:-\$(touch $(mark 9))}"
add "newlines and a here-document end" "first line"$'\n'"INK_EOF"$'\n'"touch $(mark 10)"
add "other characters" "é漢字 \\ % & | < > ~"$'\t'"*?[a] -n"
tail="'; touch $(mark 12); '"
long=$(printf '%*s' $((65534 - ${#tail})) '' | tr ' ' a)
add "65,534 characters ending in a break-out" "$long$tail"

fails=0
for i in "${!payloads[@]}"; do
    p=${payloads[$i]}
    printf '%s' "$p" >"$dir/payload"
    rm -f "$dir/got"
    keys -M ctrl a -m ctrl -k BackSpace
    wl-copy <"$dir/payload"
    keys -M ctrl v -m ctrl
    keys -k Return
    for _ in $(seq 1 50); do [[ -e $dir/got ]] && break; sleep 0.1; done
    want="$dir/payload"
    [[ $mode == empty ]] && want=/dev/null
    verdict=ok why=""
    if [[ ! -e $dir/got ]]; then
        verdict=FAIL why="the command never ran"
    elif ! cmp -s "$dir/got" "$want"; then
        verdict=FAIL why="received $(wc -m <"$dir/got") characters, not the $([[ $mode == empty ]] && echo 0 || echo "${#p}") expected"
    fi
    for m in "$dir"/marker-*; do
        [[ -e $m ]] || continue
        verdict=FAIL why="${why:+$why; }a shell ran a payload's command (${m##*/} created)"
        rm -f "$m"
    done
    [[ $verdict == ok ]] || fails=$((fails + 1))
    printf '%-4s %s (%d characters)%s\n' "$verdict" "${names[$i]}" "${#p}" "${why:+: $why}"
done

if ((fails)); then
    echo "$fails of ${#payloads[@]} payloads failed"
    exit 1
fi
echo "all ${#payloads[@]} payloads passed"
