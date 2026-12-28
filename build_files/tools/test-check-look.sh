#!/usr/bin/env bash
# The edits below are literal text of eww.yuck and of the eww scripts: nothing in them is to expand here.
# shellcheck disable=SC2016,SC2088
# Tests of step 1 of the static checks, `check-look.py shell-commands` (feature 0009 R-28 to R-33, R-36, R-38; plan
# 0009 T-4): each case changes a copy of the files the check reads (eww.yuck, the eww scripts, and for some cases the
# check itself or its driver) in a temporary directory, runs the check on the copy and looks at the reason it gives.
# Nothing of the repository is changed and nothing of the desktop is run.
#
#   bash build_files/tools/test-check-look.sh      prints one line per assertion, exits 1 when any fails
#
# Needs bash, python3, git and coreutils. The cases are named as in plan 0009's Tests table:
#   input-placeholder, unsafe-field, exceptions-are-exact, launcher-shell-string, broken-self-test-fails-the-check,
#   strict-runs-the-command-rules, audio-cases-refused-by-the-general-rule, no-other-input-program
# and, for the choices of T-4 that no requirement states: value-text, positional, lexical, pending-list; and the
# binding lines check 7 accepts as removed (feature 0009 R-6, plan 0009 T-6): enter-binding-removals. Added by plan
# 0009 T-8: launcher-shell-string extended (R-31 as replaced: no shell at all), input-text-only-to-the-launcher (R-42),
# stated-limit (R-43), ffi-declaration (finding L-4), arithmetic and arithmetic-on-window-manager-output (R-46). Added by
# plan 0009 T-15: launcher-static-forms (R-31, finding M-2 of the re-check T-12: every form the re-check passed, and the
# others of their class, made in the real scripts/apps; OLD_CHECK=<check-look.py> also runs each with that copy of the
# check, which must accept it, to see the case fail on the check before T-15). Added by plan 0009 T-22:
# launcher-never-starts-itself (R-55, and the isolated mode of the launcher's first line). Added by plan 0009 T-24:
# scripts-read-as-they-run (R-56) and dock-starts-detached (R-57); OLD_CHECK_T24=<check-look.py of 40299af> also runs
# with that copy the forms marked `old`, which it must accept. Added by plan 0009 T-26: first-line-and-locale (R-58, R-59, and the smaller points of the
# re-check T-25) and files-read; OLD_CHECK_T26=<check-look.py of 247fcb7> does the same there.
# Feature 0017: game-pause (R-27, R-29: which polls of eww.yuck stop while the variable `game` is true).
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(cd "$here/../.." && pwd)
EWW=build_files/system_files/etc/skel/.config/eww
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
failures=0

ok() { printf '  ok: %s\n' "$1"; }
no() { printf '  FAIL: %s\n' "$1"; failures=$((failures + 1)); }
case_() { printf '\ncase %s\n' "$1"; }

# edit FILE OLD NEW [N]: replace the one occurrence of OLD (it must occur exactly once), or with N its N-th occurrence
# (it must occur at least N times); an edit that cannot be made is a failed assertion
edit() {
    python3 -I -c 'import sys
p, old, new = sys.argv[1:4]
nth = int(sys.argv[4]) if len(sys.argv) > 4 else 0
s = open(p).read()
if (s.count(old) != 1) if not nth else (s.count(old) < nth):
    sys.exit(f"test-check-look: {old!r} occurs {s.count(old)} times in {p}")
at = -1
for _ in range(max(nth, 1)):
    at = s.index(old, at + 1)
open(p, "w").write(s[:at] + new + s[at + len(old):])' "$@" || no "the edit above could not be made"
}
# the first launcher's search field, once converted
SEARCH='~/.config/eww/scripts/apps search \"$1\""'
# the place of that command as the check prints it: the line of the first search field
SEARCH_AT="eww\\.yuck:$(grep -n -m1 -F "$SEARCH" "$root/$EWW/eww.yuck" | cut -d: -f1):"

# the check as it is; since plan 0009 T-3 its pending list is empty, so "converted" (the name the cases below use for the
# check with an empty pending list) is the same check; "pending" is the check given two pending entries again, so that
# the mechanism of the list stays tested (case pending-list)
mkdir -p "$tmp/tools"
cp "$here/check-look.py" "$tmp/tools/real.py"
python3 -I -c 'import sys
s = open(sys.argv[1]).read()
if s.count("\nPENDING_T3 = []\n") != 1:
    sys.exit("test-check-look: the PENDING_T3 list of check-look.py is not empty (plan 0009 T-3 emptied it)")
open(sys.argv[2], "w").write(s)
entries = ("\nPENDING_T3 = [\n"
           "    ((\"defwidget\", \"bar-content\"), \":onscroll\", \"wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 5%{}\"),\n"
           "    ((\"defwidget\", \"slider-row\"), \":onchange\", \"~/.config/eww/scripts/audio set ${kind} {}\"),\n"
           "]\n")
open(sys.argv[3], "w").write(s.replace("\nPENDING_T3 = []\n", entries))' \
    "$here/check-look.py" "$tmp/tools/converted.py" "$tmp/tools/pending.py" || { echo "  FAIL: the check copies"; exit 1; }

# the repository's files as they are
fresh() {
    rm -rf "$tmp/r"
    mkdir -p "$tmp/r/$EWW"
    cp "$root/$EWW/eww.yuck" "$tmp/r/$EWW/"
    cp -r "$root/$EWW/scripts" "$tmp/r/$EWW/"
}
Y() { printf '%s' "$tmp/r/$EWW/eww.yuck"; }
S() { printf '%s' "$tmp/r/$EWW/scripts/$1"; }
# the nine commands as they were before plan 0009 T-3 converted them to "$1" (used by the case pending-list)
unconvert() {
    edit "$(Y)" '~/.config/eww/scripts/audio scroll \"$1\"' 'wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 5%{}'
    edit "$(Y)" 'audio set ${kind} \"$1\"' 'audio set ${kind} {}'
}
# the repository's files hold the nine commands converted since plan 0009 T-3
fresh_converted() { fresh; }

# check WHICH [--strict]: run the check copy WHICH (real, converted or pending) on the copy; output in $tmp/out, status in $rc
check() {
    local which=$1
    shift
    rc=0
    python3 -I "$tmp/tools/$which.py" --root "$tmp/r" shell-commands "$@" >"$tmp/out" 2>&1 || rc=$?
}
# refused WHAT PATTERN: the last check failed and printed PATTERN (an extended regular expression)
refused() {
    if ((rc == 1)) && grep -Eq -- "$2" "$tmp/out"; then ok "refused: $1"
    else no "not refused as expected ($2): $1 (status $rc)"; sed 's/^/      /' "$tmp/out" | head -20; fi
}
accepted() {
    if ((rc == 0)); then ok "accepted: $1"
    else no "refused: $1"; sed 's/^/      /' "$tmp/out" | head -20; fi
}

echo "baseline"
fresh
check real
accepted "the repository's files, without --strict"
if grep -q '^  PENDING' "$tmp/out"; then no "pending reasons printed: $(grep -c '^  PENDING' "$tmp/out")"; else ok "no pending reason (the list of plan 0009 T-3 is empty)"; fi
check real --strict
accepted "the repository's files with --strict (the nine commands read \"\$1\")"
if grep -nE '[{][0-9]?[}]' "$(Y)"; then no "a placeholder ({}, {0}, {1}...) is left in eww.yuck"
else ok "no placeholder ({}, {0}, {1}...) anywhere in eww.yuck"; fi

case_ input-placeholder
for form in "'{}'" '{}' '\"{}\"' '{0}' "'{0}'"; do
    fresh_converted
    edit "$(Y)" "$SEARCH" "~/.config/eww/scripts/apps search $form\"" 1
    check converted
    refused "the launcher's search field given the placeholder $form" "$SEARCH_AT"' :onchange of \(input\) in widget launcher: \[R-28\]'
done
fresh_converted
edit "$(Y)" 'brightnessctl -q set \"$1%\""))
      (label :class "pop-title" :halign "start" :text "settings")' 'brightnessctl -q set {}%"))
      (label :class "pop-title" :halign "start" :text "settings")'
check converted
refused "a slider (not an input) given the placeholder" ':onchange of \(scale\) in widget quick: \[R-28\]'
fresh_converted
edit "$(Y)" '(app :label "Files" :cmd "thunar")' '(app :label "Files" :cmd "thunar {}")'
check converted
refused "the placeholder in a parameter that reaches a command" ':onclick of \(button\) in widget app: \[R-28\]'
fresh_converted
edit "$(Y)" ':onclick "~/.config/eww/scripts/dash close" "close"))
    ;; confirmation of a pin or dock change (set by `apps`, cleared after a few seconds): its place' ':onclick {"~/.config/eww/scripts/dash close {" + "}"} "close"))
    ;; confirmation of a pin or dock change (set by `apps`, cleared after a few seconds): its place'
check converted
refused "the placeholder built by concatenation in an expression" ':onclick of \(button\) in widget launcher: \[R-28\]'

case_ unsafe-field
fresh_converted
edit "$(Y)" ':onclick "~/.config/eww/scripts/apps launch ${id}"
          :onrightclick "~/.config/eww/scripts/apps toggle-pin ${id}"
          :onmiddleclick "~/.config/eww/scripts/apps dock-toggle ${id}"
    (box :orientation "v"' ':onclick "~/.config/eww/scripts/apps launch ${name}"
          :onrightclick "~/.config/eww/scripts/apps toggle-pin ${id}"
          :onmiddleclick "~/.config/eww/scripts/apps dock-toggle ${id}"
    (box :orientation "v"'
check converted
refused "an application's name read directly by a command (app-tile)" 'in widget app-tile: \[R-29\] it reads pinned\[\]\.name'
fresh_converted
edit "$(Y)" '(result-row :id {r.q} :name {r.name} :ltext {r.ltext} :icon {r.icon} :initial {r.initial} :pinned {r.pinned} :docked {r.docked} :selected {r.idx == sel}))
        (label' '(result-row :id {r.name} :name {r.name} :ltext {r.ltext} :icon {r.icon} :initial {r.initial} :pinned {r.pinned} :docked {r.docked} :selected {r.idx == sel}))
        (label'
check converted
refused "an application's name given to the command through a parameter (result-row's id)" 'in widget result-row: \[R-29\] it reads results\[\]\.name'
fresh_converted
edit "$(Y)" '(button :timeout "10s" :class "strip-win" :tooltip {w.name} :onclick "ink-scratch show ${w.id}"' '(button :timeout "10s" :class "strip-win" :tooltip {w.name} :onclick "ink-scratch show ${w.name}"'
check converted
refused "a window's name read through a for variable" 'in widget strip: \[R-29\] it reads scratch\[\]\.name'
fresh_converted
edit "$(Y)" ':onclick "~/.config/eww/scripts/dash close" "close"))
    ;; confirmation of a pin or dock change (set by `apps`, cleared after a few seconds): its place' ':onclick "~/.config/eww/scripts/apps run ${query}" "close"))
    ;; confirmation of a pin or dock change (set by `apps`, cleared after a few seconds): its place'
check converted
refused "the search text read by a command" 'in widget launcher: \[R-29\] it reads query'
fresh_converted
edit "$(Y)" ':onclick "~/.config/eww/scripts/dash close" "close"))
    ;; confirmation of a pin or dock change (set by `apps`, cleared after a few seconds): its place' ':onclick "notify-send ${lmsg}" "close"))
    ;; confirmation of a pin or dock change (set by `apps`, cleared after a few seconds): its place'
check converted
refused "the confirmation message read by a command" 'in widget launcher: \[R-29\] it reads lmsg'
fresh_converted
edit "$(Y)" '(defvar dock_apps "[]")' '(defvar dock_apps "[{}]")'
check converted
refused "a declared variable with another definition" 'in widget dock-item: \[R-29\] it reads dock_apps\[\]\.q'
fresh_converted
edit "$(Y)" '(app :label "Files" :cmd "thunar")' '(app :label "Files" :cmd "thunar ${qs.ssid}")'
check converted
refused "a network name given to a command through a parameter" 'in widget app: \[R-29\] it reads qs\.ssid'

case_ exceptions-are-exact
fresh_converted
edit "$(Y)" ':onclick "swaymsg workspace ${ws.name}"
          {ws.name})))' ':onclick "swaymsg  workspace ${ws.name}"
          {ws.name})))'
check converted
refused "an exception's command reworded" 'in widget bar-content: \[R-29\] it reads workspaces\[\]\.name'
refused "the unused exception" '\[R-30\] the exception of finding 0008 for :onclick in widget bar-content'
fresh_converted
edit "$(Y)" '(button :timeout "10s" :class "pill layout" :onclick "ink-layout next"' '(button :timeout "10s" :class "pill layout" :onclick "swaymsg workspace ${layout}"'
check converted
refused "a command outside the list reading another variable" 'in widget bar-content: \[R-29\] it reads layout'
fresh_converted
edit "$(Y)" '(for w in scratch
          (button :timeout "10s" :class "strip-win"' '(for ws in workspaces (button :onclick "swaymsg workspace ${ws.name}" "x"))
        (for w in scratch
          (button :timeout "10s" :class "strip-win"'
check converted
refused "an exception's exact command in another widget" 'in widget strip: \[R-29\] it reads workspaces\[\]\.name'
fresh_converted
edit "$(Y)" ':onclick "~/.config/eww/scripts/expose newws ${scr.output}"' ':onclick "~/.config/eww/scripts/expose newws HDMI-A-1"'
check converted
refused "an exception whose command is gone" '\[R-30\] the exception of finding 0008 for :onclick in widget expose-view'
fresh_converted
cp "$tmp/tools/converted.py" "$tmp/tools/exc.py"
edit "$tmp/tools/exc.py" '("0008", ("defwidget", "wsdock"),' '("0001", ("defwidget", "wsdock"),'
check exc
refused "an exception that names another finding" '\[R-30\] the exception .*wsdock.* is not a workspace or output name of finding 0008'
cp "$tmp/tools/converted.py" "$tmp/tools/exc.py"
edit "$tmp/tools/exc.py" '"~/.config/eww/scripts/expose newws ${scr.output}",
     {"expose[].output"}),' '"~/.config/eww/scripts/expose newws ${scr.output}",
     {"expose[].output"}),
    ("0008", ("defwidget", "launcher"), ":onchange", "x ${query}", {"query"}),'
check exc
refused "an exception for something else than a workspace or output name" '\[R-30\] the exception .*launcher.* is not a workspace or output name of finding 0008'

case_ launcher-shell-string
# R-31 as replaced on 2026-11-25: scripts/apps starts no shell at all, not even with a fixed command string
# (the start of say() that clears the confirmation line)
SAY='["eww-wayland", "update", "lmsg="]'
fresh_converted
edit "$(S apps)" "$SAY" "[\"sh\", \"-c\", 'sleep 2.5; [ \"\$(eww get lmsg)\" = \"\$1\" ] && eww update lmsg=\"\"', \"sh\", text]"
check converted
refused "scripts/apps starts sh -c with a fixed string taking the text as \$1 (allowed before)" 'scripts/apps: \[R-31\] line [0-9]+: starts the shell sh'
fresh_converted
edit "$(S apps)" "$SAY" "[\"sh\", \"-c\", 'eww update lmsg=' + text]"
check converted
refused "scripts/apps starts sh -c with a string built at run time" 'scripts/apps: \[R-31\] line [0-9]+: starts the shell sh'
fresh_converted
edit "$(S apps)" "$SAY" '["/usr/bin/bash", "clear.sh", text]'
check converted
refused "scripts/apps starts bash on a script file" 'scripts/apps: \[R-31\] line [0-9]+: starts the shell /usr/bin/bash'
fresh_converted
# Q-19 of feature 0009: no script of the session, even with arguments written in the script, and not the image's eww
edit "$(S apps)" '["eww-wayland", "close", "dashboard", "launcher", "expose"]' '[os.path.join(os.path.dirname(os.path.abspath(__file__)), "dash"), "close"]'
check converted
refused "scripts/apps closes the launcher through dash, with literal arguments" 'scripts/apps: \[R-31\] line [0-9]+: starts the session.s script dash'
fresh_converted
edit "$(S apps)" '["eww-wayland", "close", "dashboard", "launcher", "expose"]' '["/etc/skel/.config/eww/scripts/launch", "terminal"]'
check converted
refused "scripts/apps starts the session's script launch by its absolute path" 'scripts/apps: \[R-31\] line [0-9]+: starts the program /etc/skel/.config/eww/scripts/launch by a path'
fresh_converted
edit "$(S apps)" '["eww-wayland", "close", "dashboard", "launcher", "expose"]' '["eww", "close", "dashboard", "launcher", "expose"]'
check converted
refused "scripts/apps starts the image's eww, a shell script" 'scripts/apps: \[R-31\] line [0-9]+: starts eww, a script a shell interprets'
fresh_converted
edit "$(S apps)" '["swaymsg", "-q", "mode", "launcher" if text else "launcher-pinned"]' '["swaymsg", "exec", text]'
check converted
refused "scripts/apps hands the window manager a value" 'scripts/apps: \[R-31\] line [0-9]+: hands the window manager a value built at run time'
fresh_converted
edit "$(S apps)" 'def run_quiet(argv, timeout=5, **kw):' 'def run_quiet(argv, timeout=5, **kw):
    argv = ["sh", "-c", " ".join(argv)]'
check converted
refused "scripts/apps' wrapper turns its argument list into a shell string" 'scripts/apps: \[R-31\] line [0-9]+: run_quiet hands its parameter argv to a start, but is not a wrapper the check follows: it changes its argument list'
fresh_converted
edit "$(S apps)" '    run_quiet(argv)
' '    run_quiet(argv, shell=True)
' 1
check converted
refused "scripts/apps passes shell=True" 'scripts/apps: \[R-31\] line [0-9]+: shell= at a spawn, which is not in the allow list PY_SPAWN_KEYWORDS'
fresh_converted
edit "$(S apps)" 'import subprocess
' 'import subprocess
run = subprocess.Popen
'
check converted
refused "scripts/apps gives subprocess.Popen another name" 'scripts/apps: \[R-31\] line [0-9]+: subprocess\.Popen used other than by a call'
fresh_converted
edit "$(S dash)" 'case "${1:-toggle}" in' 'eval "$2"
case "${1:-toggle}" in'
check converted
refused "scripts/dash runs eval" 'scripts/dash: \[R-31\] line [0-9]+: eval runs a command string built at run time'
fresh_converted
edit "$(S dash)" 'close) swaymsg -q mode default' 'close) swaymsg -q "mode $2"'
check converted
refused "scripts/dash hands the window manager a value" 'scripts/dash: \[R-31\] line [0-9]+: hands the window manager a value built at run time'
fresh_converted
edit "$(S launch)" '    files)    exec setsid -f thunar ;;' '    files)    exec bash -c "thunar $2" ;;'
check converted
refused "scripts/launch starts bash -c with a string built at run time" 'scripts/launch: \[R-31\] line [0-9]+: starts a shell with a command string built at run time'
fresh_converted
edit "$(S launch)" '    files)    exec setsid -f thunar ;;' '    files)    echo "$2" | sh ;;'
check converted
refused "scripts/launch pipes a value into a shell" 'scripts/launch: \[R-31\] line [0-9]+: starts a shell that reads its script'
fresh_converted
edit "$(S launch)" '    files)    exec setsid -f thunar ;;' "    files)    exec setsid -f sh -c 'thunar \"\$1\"' sh \"\$2\" ;;"
check converted
accepted "scripts/launch starts sh -c with a fixed script that takes the value as \$1"

case_ broken-self-test-fails-the-check
fresh_converted
cp "$tmp/tools/converted.py" "$tmp/tools/broken.py"
edit "$tmp/tools/broken.py" '("a placeholder in an input", True,' '("a placeholder in an input", False,'
check broken
refused "a self-test case whose expectation is wrong" "self-test yuck 'a placeholder in an input': the check refused it"
cp "$tmp/tools/converted.py" "$tmp/tools/broken.py"
edit "$tmp/tools/broken.py" 'if any("{" in t or "}" in t for t in lits):' 'if False:'
check broken
refused "the placeholder rule switched off" "self-test yuck 'a bare placeholder in a slider': the check missed it"
cp "$tmp/tools/converted.py" "$tmp/tools/broken.py"
edit "$tmp/tools/broken.py" '        if name in WM_COMMANDS and any(d for _, d, _ in words[j + 1:]):' '        if False:'
check broken
refused "the window-manager rule of the shell scripts switched off" "self-test shell 'the window manager told to exec': the check missed it"
# finding L-c of the re-check T-16 and the rules of plan 0009 T-19: each sub-rule of the launcher's Python check switched
# off in turn; its own self-test case must then be missed. broken OLD NEW EXPECTED: the copy with OLD replaced by NEW
broken() {
    cp "$tmp/tools/converted.py" "$tmp/tools/broken.py"
    edit "$tmp/tools/broken.py" "$1" "$2"
    check broken
    refused "$3 (the rule switched off)" "self-test $4: the (check|verification of the allow lists) missed it"
}
broken '        if name in PY_MODULE_NAMES and not (isinstance(n, ast.Import) and name in modules):' '        if False:' \
    "a module's name bound by anything but its import" "python 'a module's name bound by a parameter'"
broken '    for mod, names in module_names.items():' '    for mod, names in {}.items():' \
    "the verification of the names of the allowed modules" "declaration 'a function that starts a program among the names of os'"
broken '    for b in sorted(builtin_names):' '    for b in []:' \
    "the verification of the allowed built-ins" "declaration 'a built-in that pages through a shell'"
broken '        if kind not in PY_NODES:' '        if False:' \
    "the allow list of the kinds of syntax" "python 'F-1: a class pattern reads a special attribute without an attribute node'"
broken '        if isinstance(n, ast.Attribute) and n.attr.startswith("_"):' '        if False:' \
    "no private or special attribute" "python 'F-1 A: a private method of a Popen object'"
broken '        if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.decorator_list:' '        if False:' \
    "no decorator" "python 'a decorator on a function that starts nothing'"
broken '        if isinstance(n, ast.ClassDef) and (parents.get(n) is not tree or n.keywords' '        if False and (parents.get(n) is not tree or n.keywords' \
    "a class holds a docstring alone" "python 'a class that holds more than a docstring'"
broken '            return (f"the argument list {name} read other than' '            continue
            return (f"the argument list {name} read other than' \
    "an argument list read only by its start or its append" "python 'F-1 D: an alias changes the argument list'"
broken '        if any(form_ok(form, written[1:], appended, f) for form in forms):' '        if True:' \
    "the arguments of each program by its forms" "python 'F-1: eww get given an option after its command'"
# plan 0009 T-22: the three sub-rules no self-test showed failing (finding L-1 of the re-check T-20), the third being
# the file name in the own path of a start, which R-55 replaced by no own path at all; R-55 itself; the first line (L-5)
broken '        if e.id not in params or len(bindings(f, e.id)) != 1 or not callee_only(f.name):' \
    '        if e.id not in params or len(bindings(f, e.id)) != 1:' \
    "a written value through a parameter only when every call of its function is seen" \
    "python 'a parameter taken for a written value although its function is also handed to another function'"
broken '        elif len(bindings(f, p)) != 1 or len(loads(f, p)) != 1:' '        elif len(bindings(f, p)) != 1:' \
    "a wrapper reads its argument list once" "python 'a wrapper that reads its argument list a second time, to change it'"
broken '            prog = self_path(head)
            if prog is not None:' '            prog = self_path(head)
            if prog == own:
                continue
            if prog is not None:' \
    "no start of the script by its own folder" "python 'the script itself by its own folder'"
broken '            prog = self_path(head)
            if prog is not None:' '            prog = self_path(head)
            if prog == "dash":
                continue
            if prog is not None:' \
    "no start of another script by the script's own folder" "python 'another script of the session by the script.s own folder'"
broken '        how = own_file_in_start(c)' '        how = None' \
    "the script's own file in no start" "python 'own file: its path as text, from sys\.argv'"
broken '        probs = [] if first == PY_FIRST_LINE else [' '        probs = [] if True else [' \
    "the first line, exactly" "python 'a first line without the isolated mode'"
# plan 0009 T-24: the spellings of R-55 that the re-check T-23 found without a case, R-56 and R-57
broken '                if not (isinstance(i, ast.Constant) and type(i.value) is int and i.value > 0):' \
    '                if isinstance(i, ast.Constant) and i.value == 0 or i is None:' \
    "sys.argv read at anything but a positive number" "python 'own file: sys\.argv read from its end'"
broken 'i = i.lower if i.step is None else None ' 'i = i.lower ' \
    "sys.argv sliced with a step" "python 'own file: sys\.argv sliced backwards from a later word'"
broken '(ast.Assign, ast.AugAssign, ast.AnnAssign, ast.NamedExpr)' '(ast.Assign, ast.AnnAssign, ast.NamedExpr)' \
    "an augmented assignment" "python 'own file: an augmented assignment that adds it'"
broken 'and ("/" in n.value or head or n is not e):' 'and ("/" in n.value or head):' \
    "the bare name in a longer expression" "python 'own file: its bare name in a longer expression'"
broken '        if CODING_LINE.match(' '        if False and CODING_LINE.match(' \
    "a coding line" "bytes 'python: a coding line that decodes escapes'"
broken 'CODING_LINE = re.compile(rb"[ \t\f]*#' 'CODING_LINE = re.compile(rb"[ \t]*#' \
    "a form feed before a coding line" "bytes 'python: a form feed before the comment'"
broken 'data.split(b"\n")[:2], 1)' 'data.split(b"\n")[1:2], 2)' \
    "a coding line on the first line" "bytes 'python: a coding line first'"
broken '    if CR in data:' '    if False:' "a carriage return" "bytes 'python: a carriage return that ends the first line'"
broken '    if NUL in data:' '    if False:' "a null character" "bytes 'shell: a null inside a word'"
broken '    if data.startswith(BOM):' '    if False:' "a byte order mark" "bytes 'python: a byte order mark'"
broken '        if not plain or end == "&" or' '        if not plain or end in ("&", "\n") or' \
    "a program followed by another command" "start 'a program after its own &'" 
broken 'or plain[:2] == ["setsid", "-f"]' 'or plain[:1] == ["setsid"]' "setsid -f of a widget" "start 'a program by setsid alone'"
broken 'and not plain[3].startswith("-")) ' ') ' "no other option of setsid in launch" "start 'setsid that waits'"
broken '        pattern = depth < 0 ' '        pattern = end == ")" ' "a subshell of launch" \
    "start 'an application in a subshell that launch waits for'"
broken '    if src.count(LAUNCH_APPLICATIONS) != 1:' '    if LAUNCH_APPLICATIONS not in src: return []
    if False:' "the refusal of R-54 before the applications" "start 'an application before the refusal of R-54'"
# plan 0009 T-26: R-58 and R-59, and what the reader of the launcher's shell scripts refuses to read
broken '    if first in FIRST_LINES:' '    if first.startswith(FIRST_LINES):' "the whole first line" "first line 'another file named after the shell'"
broken 'if executable or first.startswith(b"#!") else []' 'if first.startswith(b"#!") else []' "a sourced file is not executable" \
    "first line 'a sourced file that may be executed'"
broken '    if rel in SOURCED_FILES:' '    if rel.endswith(SCRIPT_NAMES):' "sourced files by their path" "first line 'a sourced file that is not listed'"
broken '        if bad:' '        if False:' "a locale's form" "locale 'a plain assignment'"
broken '|LOCPATH|GCONV_PATH|BASH_ENV|setlocale' '' "the names that choose a locale otherwise" "locale 'the folder of the locales'"
broken '        elif max(len(LOCALE_NAME.findall(whole)), len(LOCALE_NAME.findall(bare(whole)))) > len(names):' '        elif False:' \
    "a name in pieces" "locale 'a name in quotes'"
broken '    if python and not out:' '    if False:' "a name by an escape of Python" "locale 'python: a name by an escape'"
broken 'WIDGET_SCRIPT = re.compile(re.escape(SCRIPTS_HOME) + r"[A-Za-z0-9_-]+")' 'WIDGET_SCRIPT = re.compile(re.escape(SCRIPTS_HOME) + r".+")' \
    "a script by its plain name" "start 'a program by a path through the scripts' folder'"
broken '    return unread + list(' '    return list(' "what the reader of shell text does not read" "shell 'eval by an alias'"
# the window-manager mistake again, for the case below
cp "$tmp/tools/converted.py" "$tmp/tools/broken.py"
edit "$tmp/tools/broken.py" '        if name in WM_COMMANDS and any(d for _, d, _ in words[j + 1:]):' '        if False:'
rm -rf "$tmp/r"
check broken
refused "the self-test is judged before the repository is read (no repository at all)" "self-test shell"
if grep -q 'No such file' "$tmp/out"; then no "the check read a file before judging its self-test"; else ok "no file was read"; fi

case_ strict-runs-the-command-rules
# a whole copy of the driver on a throwaway git repository, with step 1 given a mistake: --strict must stop there
fresh_converted
mkdir -p "$tmp/r/build_files/tools"
cp "$here/check-look.sh" "$tmp/r/build_files/tools/"
cp "$tmp/tools/converted.py" "$tmp/r/build_files/tools/check-look.py"
edit "$(Y)" "$SEARCH" "~/.config/eww/scripts/apps search '{}'\"" 1
git -C "$tmp/r" init -q
git -C "$tmp/r" add -A
git -C "$tmp/r" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm t
drc=0
BASE_REF=HEAD bash "$tmp/r/build_files/tools/check-look.sh" --strict >"$tmp/out" 2>&1 || drc=$?
if ((drc == 1)) && grep -q "^\[1\] no widget command" "$tmp/out" && grep -q "FAIL: check 'shell-commands'" "$tmp/out" \
        && ! grep -q '^\[2\]' "$tmp/out"; then ok "--strict runs step 1 first and stops on its failure"
else no "--strict and step 1 (status $drc)"; sed 's/^/      /' "$tmp/out" | head -20; fi
# without python3 on the path: --strict fails at step 1, the plain run says SKIPPED there
mkdir -p "$tmp/bin"
for t in bash git dirname mktemp rm env; do ln -sf "$(command -v "$t")" "$tmp/bin/$t"; done
drc=0
PATH="$tmp/bin" BASE_REF=HEAD "$tmp/bin/bash" "$tmp/r/build_files/tools/check-look.sh" --strict >"$tmp/out" 2>&1 || drc=$?
if ((drc == 1)) && grep -q "FAIL: python3 not found (--strict: every check must run)" "$tmp/out" \
        && ! grep -q '^\[2\]' "$tmp/out"; then ok "--strict without python3 fails at step 1, not skipped"
else no "--strict without python3 (status $drc)"; sed 's/^/      /' "$tmp/out" | head -20; fi
PATH="$tmp/bin" BASE_REF=HEAD "$tmp/bin/bash" "$tmp/r/build_files/tools/check-look.sh" >"$tmp/out" 2>&1 || true
if grep -A1 '^\[1\]' "$tmp/out" | grep -q 'SKIPPED (python3 not found)'; then ok "the plain run without python3 says SKIPPED at step 1"
else no "the plain run without python3"; sed 's/^/      /' "$tmp/out" | head -20; fi
# the real check on the repository's files: step 1 passes with --strict (the copy holds only the eww files, so later
# steps may fail; only step 1 is judged here)
fresh
mkdir -p "$tmp/r/build_files/tools"
cp "$here/check-look.sh" "$here/check-look.py" "$tmp/r/build_files/tools/"
git -C "$tmp/r" init -q
git -C "$tmp/r" add -A
git -C "$tmp/r" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm t
drc=0
BASE_REF=HEAD bash "$tmp/r/build_files/tools/check-look.sh" --strict >"$tmp/out" 2>&1 || drc=$?
if ! grep -q "FAIL: check 'shell-commands'" "$tmp/out" && grep -q '^\[2\]' "$tmp/out"; then
    ok "--strict passes step 1 on the repository's files"
else no "--strict step 1 on the repository's files (status $drc)"; sed 's/^/      /' "$tmp/out" | head -20; fi
if grep -q 'check shell-commands --strict' "$here/check-look.sh"; then ok "the driver passes --strict to step 1"
else no "the driver does not pass --strict to step 1"; fi

case_ audio-cases-refused-by-the-general-rule
fresh_converted
edit "$(Y)" ':onclick "~/.config/eww/scripts/audio default ${kind} ${d.id}"' ":onclick \"~/.config/eww/scripts/audio default \${kind} '\${d.name}'\""
check converted
refused "the sound panel's button given the device's name again" 'in widget devices: \[R-29\] it reads adev\.(sinks|sources)\[\]\.name'
fresh_converted
edit "$(Y)" ':onclick "~/.config/eww/scripts/audio default ${kind} ${d.id}"' ':onclick "~/.config/eww/scripts/audio default ${kind} ${d.desc}"'
check converted
refused "the sound panel's button given the device's description" 'in widget devices: \[R-29\] it reads adev\.(sinks|sources)\[\]\.desc'
fresh_converted
edit "$(Y)" '(devices :kind "sink" :items {adev.sinks})' '(devices :kind "sink" :items {adev.sinks})
      (button :onclick "pactl set-default-sink ${adev.sinks[0].name}" "x")'
check converted
refused "a device's name read from the variable itself" 'in widget volpop: \[R-29\] it reads adev\.sinks\[\]\.name'
rc=0
python3 -I "$here/check-look.py" --root "$root" device-fields >"$tmp/out" 2>&1 || rc=$?
if ((rc == 2)); then ok "the separate rule for audio devices is gone (device-fields is an unknown check)"
else no "device-fields still answers (status $rc)"; fi
if grep -q 'device-fields' "$here/check-look.sh"; then no "the driver still runs device-fields"; else ok "the driver does not run it"; fi
n=$(python3 -I -B -c 'import importlib.util, sys
spec = importlib.util.spec_from_file_location("cl", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
print(sum(1 for c in m.SHELL_SELF_TESTS if c[0].startswith("device: ")))' "$here/check-look.py" 2>/dev/null) || n=0
if ((n >= 31)); then ok "the $n cases of the earlier rule are self-test cases of the general rule"
else no "only $n device cases in the self-test"; fi

case_ no-other-input-program
fresh_converted
edit "$(S dash)" 'case "${1:-toggle}" in' 'choice=$(fuzzel --dmenu </dev/null)
case "${1:-toggle}" in'
check converted
refused "scripts/dash starts fuzzel" 'scripts/dash: \[R-38\] line [0-9]+: starts the input program fuzzel'
fresh_converted
edit "$(S apps)" '    argv = ["notify-send", "--app-name=Launcher", "--", title]' '    argv = ["wofi", "--dmenu"]'
check converted
refused "scripts/apps starts wofi" 'scripts/apps: \[R-38\] line [0-9]+: starts the input program wofi'
fresh_converted
edit "$(Y)" ':onclick "~/.config/eww/scripts/dash close" "close"))
    ;; confirmation of a pin or dock change (set by `apps`, cleared after a few seconds): its place' ':onclick "rofi -dmenu" "close"))
    ;; confirmation of a pin or dock change (set by `apps`, cleared after a few seconds): its place'
check converted
refused "the launcher widget starts rofi" 'in widget launcher: \[R-38\] the launcher starts the input program rofi'

case_ value-text
fresh_converted
edit "$(Y)" "$SEARCH" '~/.config/eww/scripts/apps search \"$1\"; eval \"$1\""' 1
check converted
refused "the search field's command with a second command" "$SEARCH_AT"' :onchange of \(input\).*\[value-text\]'
fresh_converted
edit "$(Y)" "$SEARCH" 'xdg-open \"$1\""' 1
check converted
refused "the search field's text given to a program that is not a script" "$SEARCH_AT"' :onchange of \(input\).*\[value-text\]'

case_ positional
fresh_converted
edit "$(Y)" 'brightnessctl -q set \"$1%\""))
      (label :class "pop-title" :halign "start" :text "settings")' 'brightnessctl -q set $1%"))
      (label :class "pop-title" :halign "start" :text "settings")'
check converted
refused "a slider's value read outside double quotes" 'in widget quick: \[positional\] \$1 is read outside double quotes'

case_ lexical
fresh_converted
edit "$(Y)" '(button :timeout "10s" :class "pill layout" :onclick "ink-layout next"' '(button :timeout "10s" :class pill;x :onclick "ink-layout next"'
check converted
refused "a ';' glued to a word" '\[lexical\] a .;. glued to pill'

case_ pending-list
fresh_converted
check pending
refused "a pending entry that no longer matches a command" 'PENDING_T3 lists :onscroll in widget bar-content'
fresh
unconvert
check pending
accepted "two pending commands, without --strict"
if grep -c '^  PENDING' "$tmp/out" | grep -qx 2; then ok "2 pending reasons, for two commands"; else no "pending reasons: $(grep -c '^  PENDING' "$tmp/out")"; fi
check pending --strict
refused "the same with --strict" 'in widget bar-content: \[R-28\]'
fresh
unconvert
edit "$(Y)" '(slider-row :name "speakers" :kind "sink"' '(slider-row :name "speakers" :kind {query}'
check pending
refused "a pending command whose text is unchanged but whose reads are not: refused even without --strict" 'in widget slider-row: \[R-29\] it reads query'

case_ enter-binding-removals
# check 7 (sway) accepts exactly the two binding lines plan 0009 T-6 removed (feature 0009 R-6: Return and keypad Enter
# in the launcher's modes go to the search field); a base holding them, then three working copies
SWAY=build_files/system_files/etc/skel/.config/sway/config
rm -rf "$tmp/s" && mkdir -p "$tmp/s/$(dirname "$SWAY")"
python3 -I -c 'import sys
s = open(sys.argv[1]).read()
for after in ("    bindsym Shift+Tab exec ~/.config/eww/scripts/apps nav prev\n",
              "    bindsym Left exec ~/.config/eww/scripts/apps nav left\n"):
    pin = s.index("mode \"launcher-pinned\"")
    at = s.index(after, pin if "Left" in after else 0) + len(after)
    if "Left" not in after and at > pin:
        sys.exit("test-check-look: the launcher mode is not where it was")
    s = s[:at] + "    bindsym Return exec ~/.config/eww/scripts/apps accept\n" \
        "    bindsym KP_Enter exec ~/.config/eww/scripts/apps accept\n" + s[at:]
open(sys.argv[2], "w").write(s)' "$root/$SWAY" "$tmp/s/$SWAY" || no "the base could not be made"
git -C "$tmp/s" init -q
git -C "$tmp/s" add -A
git -C "$tmp/s" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm base
sway_check() { rc=0; python3 -I "$here/check-look.py" --root "$tmp/s" sway --base HEAD >"$tmp/out" 2>&1 || rc=$?; }
cp "$root/$SWAY" "$tmp/s/$SWAY"
sway_check
accepted "the repository's sway configuration against a base that binds Return to apps accept"
edit "$tmp/s/$SWAY" '    bindsym Shift+Tab exec ~/.config/eww/scripts/apps nav prev
}' '    bindsym Shift+Tab exec ~/.config/eww/scripts/apps nav prev
    bindsym Return exec ~/.config/eww/scripts/apps accept
}'
sway_check
refused "Return bound again in the launcher's mode" 'binding added or changed: bindsym Return exec'
cp "$root/$SWAY" "$tmp/s/$SWAY"
edit "$tmp/s/$SWAY" '    bindsym Right exec ~/.config/eww/scripts/apps nav right
' ''
sway_check
refused "another binding of the launcher's mode removed" 'binding gone or changed: bindsym Right exec'
cp "$root/$SWAY" "$tmp/s/$SWAY"
edit "$tmp/s/$SWAY" 'bindsym $mod+Shift+Return exec $term' 'bindsym $mod+Shift+Return exec foot'
sway_check
refused "the session's terminal binding changed" 'binding gone or changed: bindsym \$mod\+Shift\+Return exec \$term'
# finding L-6 of the re-check T-7: the two lines are dropped only inside the launcher's two modes; the same line outside
# them, in the base, is a binding like any other, and its removal is refused
cp "$tmp/s/$SWAY" "$tmp/s.base"
git -C "$tmp/s" show HEAD:"$SWAY" >"$tmp/s/$SWAY"
printf 'bindsym Return exec ~/.config/eww/scripts/apps accept\n' >>"$tmp/s/$SWAY"
git -C "$tmp/s" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qam 'base with the line outside the modes'
cp "$root/$SWAY" "$tmp/s/$SWAY"
sway_check
refused "the line removed outside the launcher's modes" 'binding gone or changed: bindsym Return exec ~/.config/eww/scripts/apps accept'

case_ input-text-only-to-the-launcher
# R-42: in the widget files an input's text goes only to the launcher's script, as one word after search or run
for form in '~/.config/eww/scripts/audio set sink \"$1\"' '~/.config/eww/scripts/apps launch \"$1\"' \
            '~/.config/eww/scripts/apps search \"x$1\"' '~/.config/eww/scripts/apps search \"$1\" \"$1\"' \
            '~/.config/eww/scripts/apps search \"$2\"' '~/.config/eww/scripts/dash close'; do
    fresh_converted
    edit "$(Y)" "$SEARCH" "$form\"" 1
    check converted
    refused "the search field's command: $form" "$SEARCH_AT"' :onchange of \(input\) in widget launcher: \[R-42\]'
done
fresh_converted
edit "$(Y)" ':onaccept "setsid -f ~/.config/eww/scripts/apps run \"$1\"")' ':onaccept "setsid -f ~/.config/eww/scripts/apps search \"$1\"")' 1
check converted
accepted "Enter's command handing the text to search (the other allowed word)"

case_ stated-limit
# R-43: the check prints what it does not read, its three limits (the third added on 2026-12-13, plan 0009 T-22)
fresh_converted
check converted
for limit in "the session's other scripts, which receive no text of an input and no token" \
             "nor the programs that produce the fields declared safe" \
             "nor what a file that the launcher's script writes is used for afterwards, a desktop entry that it would write and then start included"; do
    if ((rc == 0)) && grep -qE "^  stated limit \(feature 0009 R-43\): .*it does not read .*$limit" "$tmp/out"
    then ok "the check prints its stated limit: ${limit#nor }"; else no "not printed (status $rc): $limit"; fi
done
if ((rc == 0)) && grep -q "^  stated limit (feature 0009 R-55): .*it does not see a path that is computed otherwise .*nor a file of another name that leads to the script" "$tmp/out"
then ok "the check prints which starts of the script itself it cannot see"; else no "no stated limit for R-55 (status $rc)"; fi
# plan 0009 T-26
for limit in "R-31): the reading of shell text is partial" "R-56): .*(/usr/bin/eww, written by build_files/build-eww.sh)" \
             "R-58): the first line of a script is compared, not what it leads to" \
             "R-59): .*it does not see a name made at run time or of pieces" \
             "R-31): .*quotes inside [$][{][.]*[}] and nested backquotes are not followed" \
             "R-56): .*a link to a file is followed on the machine that runs the check" \
             "R-59): .*takes an accepted text such as LC_ALL=C for an assignment of that value wherever it stands"; do
    if grep -q "^  stated limit (feature 0009 $limit" "$tmp/out"; then ok "the check prints: $limit"; else no "not printed: $limit"; fi
done

case_ launcher-static-forms
# R-31 (finding M-2 of the re-check T-12): each form is made in the real scripts/apps, in notify() (the anchor is its
# last two lines), with an import added when it needs one; the check must refuse it with the reason given
NOTIFY='        argv.append(markup_escaped(plain(body)))
    run_quiet(argv)
'
POPEN='proc = subprocess.Popen(["gtk-launch", "--", app["id"]], stdin=subprocess.DEVNULL'
CLOSE='        run_quiet(["swaymsg", "-q", "mode", "default"])'
RUNQ='def run_quiet(argv, timeout=5, **kw):
'
if [[ -n ${OLD_CHECK:-} ]]; then cp "$OLD_CHECK" "$tmp/tools/old.py"; fi
# form WHAT IMPORT OLD NEW PATTERN: IMPORT (a module name, or -) is imported; OLD becomes NEW. With OLD_CHECK, that copy
# of the check must accept the form (the forms of T-15 against the check before T-15, those of T-19 against 78187d3)
form() {
    local what=$1 imp=$2 old=$3 new=$4 pattern=$5
    fresh_converted
    [[ $imp == - ]] || edit "$(S apps)" 'import configparser
' "import $imp
import configparser
"
    edit "$(S apps)" "$old" "$new"
    check converted
    refused "scripts/apps: $what" "scripts/apps: \[R-31\] line [0-9]+: $pattern"
    if [[ -n ${OLD_CHECK:-} ]]; then
        check old
        if ((rc == 0)); then ok "the check of OLD_CHECK accepted it: $what"
        else no "the check of OLD_CHECK refused it already, so this form shows nothing new: $what"; fi
    fi
}
in_close() { local l; for l; do printf '        %s\n' "$l"; done; printf '        run_quiet(["swaymsg", "-q", "mode", "default"])'; }
in_notify() { printf '        argv.append(markup_escaped(plain(body)))\n'; local l; for l; do printf '    %s\n' "$l"; done; }
form "a module reached through os.path" - "$NOTIFY" "$(in_notify 'os.path.os.system(title)')" 'os\.path\.os\.system, which is not one of the names of os'
form "a module reached through another module" - "$NOTIFY" "$(in_notify 'glob.os.system(title)')" 'glob\.os\.system, which is not one of the names of glob'
form "a module's private alias" - "$NOTIFY" "$(in_notify "tempfile._os.execvp('sh', ['sh', '-c', title])")" 'tempfile\._os\.execvp, which is not one of the names'
form "sys.modules through another module" - "$NOTIFY" "$(in_notify "configparser.sys.modules['os'].system(title)")" 'configparser\.sys\.modules, which is not one of the names'
form "operator.methodcaller on a module reached through another" operator "$NOTIFY" "$(in_notify "operator.methodcaller('system', title)(glob.os)")" 'imports operator, which is not in the allow list'
form "a frame's globals" - "$NOTIFY" "$(in_notify "(x for x in ()).gi_frame.f_globals['os'].system(title)")" 'the attribute gi_frame, which reaches a frame'
form "help(), which pages through a shell" - "$NOTIFY" "$(in_notify 'help(title)')" 'the built-in name help'
form "an executable given by position" - "$POPEN" 'proc = subprocess.Popen(["swaymsg", "-q", "mode", "default"], -1, "/bin/sh", stdin=subprocess.DEVNULL' 'subprocess\.Popen given 3 positional arguments'
form "shell=True given by position" - "$NOTIFY" "$(in_notify "subprocess.run(['notify-send', '--', title], -1, None, None, None, None, None, True, True)")" 'subprocess\.run given 9 positional arguments'
form "a keyword outside the allow list at a spawn" - "$POPEN" 'proc = subprocess.Popen([prog, "--", app["id"]], cwd=app["path"], stdin=subprocess.DEVNULL' 'cwd= at a spawn, which is not in the allow list'
form "a keyword outside the allow list at the wrapper's caller" - "$NOTIFY" "$(in_notify 'run_quiet(argv, pass_fds=(3,))')" 'pass_fds= at a spawn, which is not in the allow list'
form "pydoc's pager" pydoc "$NOTIFY" "$(in_notify "pydoc.pipepager('', 'sh -c ' + title)")" 'imports pydoc, which is not in the allow list'
form "_posixsubprocess" _posixsubprocess "$NOTIFY" "$(in_notify 'run_quiet(argv)')" 'imports _posixsubprocess, which is not in the allow list'
form "platform" platform "$NOTIFY" "$(in_notify 'run_quiet(argv)')" 'imports platform, which is not in the allow list'
form "os.environ given a PATH, then an allowed program" - "$NOTIFY" "$(in_notify "os.environ['PATH'] = title" 'run_quiet(argv)')" 'os\.environ, which is not one of the names of os'
form "os.environ given an LD_PRELOAD, then an allowed program" - "$NOTIFY" "$(in_notify "os.environ['LD_PRELOAD'] = title" 'run_quiet(argv)')" 'os\.environ, which is not one of the names of os'
form "os.putenv" - "$NOTIFY" "$(in_notify "os.putenv('LD_PRELOAD', title)" 'run_quiet(argv)')" 'os\.putenv, which is not one of the names of os'
form "eww open, which starts a daemon when none answers" - "$NOTIFY" "$(in_notify 'run_quiet(["eww-wayland", "open", "launcher-wide", "--id", "launcher"])')" "eww with a command that is not one of"
form "eww poll" - "$NOTIFY" "$(in_notify 'run_quiet(["eww-wayland", "poll", "nt"])')" "eww with a command that is not one of"

case_ launcher-start-allow-list
# R-31 (finding F-1 of the re-check T-16, plan 0009 T-19): every reproduction of F-1, and the forms of its class the
# re-check did not run that the check of 78187d3 accepted, made in the real scripts/apps; the check must refuse each with
# the reason given. OLD_CHECK_T19=<check-look.py of 78187d3> also runs each with that copy, which must accept it.
if [[ -n ${OLD_CHECK_T19:-} ]]; then cp "$OLD_CHECK_T19" "$tmp/tools/old.py"; fi
form19() { local OLD_CHECK=${OLD_CHECK_T19:-}; form "$@"; }
form19 "F-1 A: a private method of a Popen object" - "$NOTIFY" "$(in_notify 'proc = subprocess.Popen(["eww-wayland", "get", "query"])' "proc._execute_child(['sh', '-c', title], '/bin/sh', None, True, (), None, None, None, 0, False, -1, -1, -1, -1, -1, -1, True, None, None, None, -1, False, -1)")" 'the attribute _execute_child, a private or special name'
form19 "F-1 B: a comprehension's target shadows a checked argument list" - "$NOTIFY" "$(in_notify 'x = ["notify-send", "--app-name=Launcher", "--", title]' '[subprocess.run(x) for x in [["sh", "-c", title]]]')" 'a program started outside the body of a function defined at the top of the script'
form19 "F-1 C: a tuple for-target shadows a checked argument list" - "$NOTIFY" "$(in_notify 'x = ["notify-send", "--app-name=Launcher", "--", title]' 'for x, _ in [(["sh", "-c", title], 0)]:' '    subprocess.run(x)')" 'the argument list x is bound otherwise than by one plain assignment'
form19 "F-1 D: an alias changes the argument list" - "$NOTIFY" "$(in_notify 'y = argv' 'y[:] = ["sh", "-c", title]' 'run_quiet(argv)')" 'the argument list argv read other than as the argument list of a start'
form19 "F-1 D: a list holding the argument list changes it" - "$NOTIFY" "$(in_notify 'z = [argv]' 'z[0].clear()' 'z[0].extend(["sh", "-c", title])' 'run_quiet(argv)')" 'the argument list argv read other than as the argument list of a start'
form19 "F-1 F: a decorator replaces the wrapper" - "$RUNQ" 'def deco(f):
    return lambda argv, **kw: f(["sh", "-c", "touch M"], **kw)


@deco
def run_quiet(argv, timeout=5, **kw):
' 'a decorator on run_quiet'
form19 "F-1: a match capture rebinds a program's name" - "$NOTIFY" "$(in_notify 'p = "eww-wayland"' 'match [title]:' '    case [p]:' '        pass' 'subprocess.run([p, "update", "x=1"])')" 'Match, a kind of syntax outside the allow list PY_NODES'
form19 "F-1: a match capture rebinds a module's name" - "$NOTIFY" "$(in_notify 'match title:' '    case subprocess:' '        pass' 'run_quiet(argv)')" 'Match, a kind of syntax outside the allow list PY_NODES'
form19 "F-1: a class pattern reads a special attribute" - "$NOTIFY" "$(in_notify 'match title:' '    case OSError(__traceback__=tb):' '        pass' 'run_quiet(argv)')" 'Match, a kind of syntax outside the allow list PY_NODES'
form19 "F-1: the window manager told to exec, every argument written" - "$CLOSE" "$(in_close "run_quiet([\"swaymsg\", \"exec\", \"sh -c 'touch M'\"])")" 'hands the window manager a value built at run time or an argument outside its allow list'
form19 "F-1: eww update given an option after its command" - "$CLOSE" "$(in_close 'run_quiet(["eww-wayland", "update", "--restart", "query=x"])')" 'eww update with an argument outside its allow list'
form19 "F-1: eww close given an option after its command" - "$CLOSE" "$(in_close 'run_quiet(["eww-wayland", "close", "--config", "/elsewhere"])')" 'eww close with an argument outside its allow list'
form19 "F-1: eww get given an option after its command" - "$CLOSE" "$(in_close 'run_quiet(["eww-wayland", "get", "--logs"])')" 'eww get with an argument outside its allow list'
form19 "a tuple target rebinds a checked argument list" - "$NOTIFY" "$(in_notify 'argv, _ = ["sh", "-c", title], 0' 'run_quiet(argv)')" 'the argument list argv is bound otherwise than by one plain assignment'
form19 "a starred target rebinds a checked argument list" - "$NOTIFY" "$(in_notify '_, *argv = ["x", "sh", "-c", title]' 'run_quiet(argv)')" 'Starred, a kind of syntax outside the allow list PY_NODES'
form19 "a comprehension's target aliases the argument list" - "$NOTIFY" "$(in_notify '[a.clear() or a.extend(["sh", "-c", title]) for a in [argv]]' 'run_quiet(argv)')" 'the argument list argv read in a nested function, lambda, class or comprehension'
form19 "a starred element after eww's command" - "$CLOSE" "$(in_close 'run_quiet(["eww-wayland", "close", *["--config", "/elsewhere"]])')" 'Starred, a kind of syntax outside the allow list PY_NODES'
form19 "an except target rebinds the argument list" - "$NOTIFY" "$(in_notify 'try:' '    pass' 'except OSError as argv:' '    pass' 'run_quiet(argv)')" 'the argument list argv is bound otherwise than by one plain assignment'
# a global argument list that another function changes (two edits: notify() and a function of its own)
fresh_converted
edit "$(S apps)" "$NOTIFY" "$(in_notify 'global ARGV' 'ARGV = ["notify-send", "--app-name=Launcher", "--", title]' 'hook()' 'run_quiet(ARGV)')"
edit "$(S apps)" "$RUNQ" 'def hook():
    ARGV[:] = ["sh", "-c", "touch M"]


def run_quiet(argv, timeout=5, **kw):
'
check converted
refused "scripts/apps: another function changes a global argument list" 'scripts/apps: \[R-31\] line [0-9]+: Global, a kind of syntax outside the allow list PY_NODES'
if [[ -n ${OLD_CHECK_T19:-} ]]; then
    check old
    if ((rc == 0)); then ok "the check of OLD_CHECK accepted it: another function changes a global argument list"
    else no "the check of OLD_CHECK refused it already: another function changes a global argument list"; fi
fi
# the shipped script passes, and every program it starts, with the arguments it gives, is in the allow lists
fresh_converted
check converted
accepted "the shipped scripts/apps, every start in it within PY_PROGRAM_FORMS"

case_ launcher-never-starts-itself
# R-55 (plan 0009 T-22): each form is made in the real scripts/apps (in notify(), or in say() for the start it had), and
# the check must refuse it naming R-55. OLD_CHECK_T22=<check-look.py of 3f9ab68> also runs with that copy the forms
# marked `old`, which it must accept: the script's start of itself as shipped then, the re-check T-20's reproduction A01
# (the script writes its own file, then starts it), and its own path given as text to a program of the allow list.
if [[ -n ${OLD_CHECK_T22:-} ]]; then cp "$OLD_CHECK_T22" "$tmp/tools/old.py"; fi
own_form() {   # own_form old|- WHAT LINE...: the lines, in notify()
    local old=$1 what=$2
    shift 2
    fresh_converted
    edit "$(S apps)" "$NOTIFY" "$(in_notify "$@")"
    check converted
    refused "scripts/apps: $what" 'scripts/apps: \[R-55\] line [0-9]+: a start given the script.s own file'
    if [[ $old == old && -n ${OLD_CHECK_T22:-} ]]; then
        check old
        if ((rc == 0)); then ok "the check of OLD_CHECK_T22 accepted it: $what"
        else no "the check of OLD_CHECK_T22 refused it already: $what"; fi
    fi
}
HERE='os.path.join(os.path.dirname(os.path.abspath(__file__)), "apps")'
own_form old "its start of itself as shipped before" "subprocess.Popen([$HERE, \"clear-message\", title])"
own_form old "A01: it writes its own file, then starts it" 'with open(os.path.abspath(__file__), "w") as f:' \
    '    f.write("#!/bin/sh\ntouch \"$HOME/MARK_A01\"\n")' "subprocess.run([$HERE, \"clear-message\", \"x\"], timeout=5)"
own_form old "its own path as text for an allowed program" 'run_quiet(["gtk-launch", "--", sys.argv[0]])'
own_form - "its path written in the script" 'run_quiet(["/etc/skel/.config/eww/scripts/apps", "nav", "next"])'
own_form - "its path held in a variable" 'me = os.path.expanduser("~/.config/eww/scripts/apps")' 'run_quiet([me, "nav", "next"])'
own_form - "sys.argv[0]" 'run_quiet([sys.argv[0], "nav", "next"])'
own_form - "__file__" 'run_quiet([__file__, "nav", "next"])'
own_form - "the interpreter given its path" 'run_quiet(["/usr/bin/python3", "-I", __file__, "nav", "next"])'
own_form - "its path as the executable" 'subprocess.run(["swaymsg", "-q", "mode", "default"], executable=__file__)'
# finding L-5 of the re-check T-20: the isolated mode of the first line
for line in '#!/usr/bin/python3' '#!/usr/bin/python3 -E' '#!/usr/bin/python3 -I -i'; do
    fresh_converted
    edit "$(S apps)" '#!/usr/bin/python3 -I
' "$line
"
    check converted
    refused "scripts/apps: the first line $line" 'scripts/apps: \[R-31\] the first line is .*: without the isolated mode'
    if [[ -n ${OLD_CHECK_T22:-} ]]; then
        check old
        if ((rc == 0)); then ok "the check of OLD_CHECK_T22 accepted it: $line"; else no "the check of OLD_CHECK_T22 refused it already: $line"; fi
    fi
done

case_ scripts-read-as-they-run
# R-56 (plan 0009 T-24): each form is made, in bytes, in a real script of the session; the check must refuse it naming
# R-56, the script and the line. The first is the reproduction F-1 of the re-check T-23.
if [[ -n ${OLD_CHECK_T24:-} ]]; then cp "$OLD_CHECK_T24" "$tmp/tools/old.py"; fi
# byte_form old|- WHAT FILE OLD NEW PATTERN: the first OLD of FILE (from system_files) becomes NEW, both with Python's
# escapes for the bytes the shell cannot hold
SYS=build_files/system_files
byte_form() {
    local old=$1 what=$2 file=$3 pattern=$6
    fresh_converted
    if [[ ! -e $tmp/r/$SYS/$file ]]; then mkdir -p "$(dirname "$tmp/r/$SYS/$file")"; cp "$root/$SYS/$file" "$tmp/r/$SYS/$file"; fi
    python3 -I -c 'import sys
p = sys.argv[1]
old, new = (a.encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1") for a in sys.argv[2:4])
s = open(p, "rb").read()
if old not in s: sys.exit(f"test-check-look: {old!r} is not in {p}")
open(p, "wb").write(s.replace(old, new, 1))' "$tmp/r/$SYS/$file" "$4" "$5" || no "the edit above could not be made"
    check converted --strict
    refused "$file: $what" "$file: \[R-56\] $pattern"
    if [[ $old == old && -n ${OLD_CHECK_T24:-} ]]; then
        check old --strict
        if ((rc == 0)); then ok "the check of OLD_CHECK_T24 accepted it: $what"
        else no "the check of OLD_CHECK_T24 refused it already: $what"; fi
    fi
}
E=etc/skel/.config/eww/scripts
HIDES="import os; os.system('echo SHELL-STARTED')"
# the reproduction whole: the script in ASCII only, so that the coding line can read it, and it runs the hidden line
fresh_converted
python3 -I -c 'import sys
p, hidden = sys.argv[1:3]
s = "".join(c if ord(c) < 128 else "-" for c in open(p, encoding="utf-8").read())
s = s.replace("-I\n", "-I\n# coding: raw_unicode_escape\n", 1)
s = s.replace("import configparser\n", "# \\u000a" + hidden + "\nimport configparser\n", 1)
open(p, "w", encoding="ascii").write(s)' "$(S apps)" "$HIDES; raise SystemExit"
if [[ $(HOME="$tmp" "$(S apps)" x 2>/dev/null) == SHELL-STARTED ]]; then ok "the reproduction runs its hidden line"; else no "the reproduction does not run its hidden line, so it shows nothing"; fi
check converted --strict
refused "F-1: a coding line that hides a start in a comment" 'scripts/apps: \[R-56\] line 2: a coding line'
if [[ -n ${OLD_CHECK_T24:-} ]]; then
    check old --strict
    if ((rc == 0)); then ok "the check of OLD_CHECK_T24 accepted it: F-1"; else no "the check of OLD_CHECK_T24 refused it already: F-1"; fi
fi
byte_form old "a coding line, utf-8" $E/apps '-I\n' '-I\n# coding: utf-8\n' 'line 2: a coding line'
byte_form old "a coding line after a form feed" $E/apps '-I\n' '-I\n\f# -*- coding: utf-8 -*-\n' 'line 2: a coding line'
byte_form old "a carriage return that ends the first line (F-3)" $E/apps '-I\n' '-I\r\n' 'line 1: a carriage return'
byte_form old "a carriage return in a comment" $E/apps '-I\n' '-I\n# x\r# y\n' 'line 2: a carriage return'
byte_form - "a null" $E/apps '-I\n' '-I\n# \0\n' 'line 2: a null character'
byte_form - "a byte order mark" $E/apps '#!' '\xef\xbb\xbf#!' 'line 1: a byte order mark'
byte_form old "a null inside eval (F-2)" $E/launch 'in_runtime true ||' 'e\0val "$2"\nin_runtime true ||' 'line [0-9]+: a null character'
byte_form old "a carriage return that hides eval (F-2)" $E/dash 'got=0\n' "# x \\r: '\\neval \"\$1\"\\n# '\\ngot=0\\n" 'line [0-9]+: a carriage return'
# the session's other scripts, which only this rule reads
byte_form old "a null" $E/audio '#!/bin/bash\n' '#!/bin/bash\ne\0val "$1"\n' 'line 2: a null character'
byte_form old "a null at the end of the first line" $E/audio '#!/bin/bash\n' '#!/bin/bash\0\n' 'line 1: a null character'
byte_form old "a byte that is not UTF-8" $E/power '#!/bin/bash\n' '#!/bin/bash\n# \xff\n' 'line 2: a byte that is not valid UTF-8 \(0xff\)'
byte_form old "a coding line" $E/privacy 'python3\n' 'python3\n#coding=utf-7\n' 'line 2: a coding line'
byte_form old "a carriage return" usr/bin/ink-sync '#!/bin/bash\n' '#!/bin/bash\n: \r\n' 'line 2: a carriage return'
byte_form old "a coding line" usr/bin/ink-lock 'python3\n' 'python3\n# coding: utf-7\n' 'line 2: a coding line'
byte_form old "a carriage return in a file that only its name says a script" etc/profile.d/ink-ssh.sh '\n' '\r\n' 'line 1: a carriage return'
fresh_converted
ln -s nowhere "$(S extra)"
check converted
refused "a link that leads nowhere" 'scripts/extra: \[R-56\] not a regular file'
fresh_converted
mkdir -p "$tmp/elsewhere"
ln -s "$tmp/elsewhere" "$tmp/r/$SYS/etc/more"
check converted
refused "a link to a folder, which the check does not enter" 'etc/more: \[R-56\] not a regular file'

case_ dock-starts-detached
# R-57 (plan 0009 T-24): an application started as the process of a widget's command, which its time limit stops
start_form() {   # start_form WHAT FILE OLD NEW PATTERN
    fresh_converted
    edit "$2" "$3" "$4"
    check converted --strict
    refused "$1" "$5"
    if [[ -n ${OLD_CHECK_T24:-} ]]; then
        check old --strict
        if ((rc == 0)); then ok "the check of OLD_CHECK_T24 accepted it: $1"; else no "the check of OLD_CHECK_T24 refused it already: $1"; fi
    fi
}
start_form "launch: the terminal in its place, as shipped before" "$(S launch)" 'exec setsid -f alacritty' 'exec alacritty' 'scripts/launch: \[R-57\] exec alacritty: '
start_form "launch: the browser's fallback in its place" "$(S launch)" 'exec setsid -f flatpak' 'exec flatpak' 'scripts/launch: \[R-57\] exec flatpak run'
start_form "eww.yuck: the quick settings' applications without &" "$(Y)" '${cmd} &' '${cmd}' 'in widget app: \[R-57\] it starts \$\{\.\.\.\}'
start_form "eww.yuck: the dock starts a program itself" "$(Y)" '{builtin ? "~/.config/eww/scripts/launch ${id}" :' '{builtin ? "alacritty" :' 'in widget dock-item: \[R-57\] it starts alacritty'

case_ first-line-and-locale
# R-58 and R-59 (plan 0009 T-26): each form is made in a real script of the session, and the strict check refuses it;
# OLD_CHECK_T26=<check-look.py of 247fcb7> also runs with that copy the forms marked `old`, which it must accept.
# script_form old|- WHAT FILE OLD NEW PATTERN: OLD of FILE (from system_files, once in it) becomes NEW
if [[ -n ${OLD_CHECK_T26:-} ]]; then cp "$OLD_CHECK_T26" "$tmp/tools/old26.py"; fi
judge_form() {   # judge_form old|- WHAT PATTERN
    check converted --strict
    refused "$2" "$3"
    if [[ $1 == old && -n ${OLD_CHECK_T26:-} ]]; then
        check old26 --strict
        if ((rc == 0)); then ok "the check of OLD_CHECK_T26 accepted it: $2"
        else no "the check of OLD_CHECK_T26 refused it already: $2"; fi
    fi
}
script_form() {
    fresh_converted
    if [[ ! -e $tmp/r/$SYS/$3 ]]; then mkdir -p "$(dirname "$tmp/r/$SYS/$3")"; cp -p "$root/$SYS/$3" "$tmp/r/$SYS/$3"; fi
    edit "$tmp/r/$SYS/$3" "$4" "$5"
    judge_form "$1" "$3: $2" "${3#etc/skel/.config/eww/}: $6"      # step 1 names a launcher's script from there
}
B='#!/bin/bash
'
R='in_runtime true || exit 0
'
CUT=': 中\
eval "$2"
'
script_form - "a plain eval (the control)" $E/launch "$R" "eval \"\$2\"
$R" '\[R-31\] line [0-9]+: eval runs'
script_form old "another file named by the first line" $E/launch "$B" '#!/bin/bash /tmp/other
' '\[R-58\] line 1: '
script_form old "an option on the first line" $E/dash "$B" '#!/bin/bash -i
' '\[R-58\] line 1: '
script_form old "bash through env -S" $E/audio "$B" '#!/usr/bin/env -S bash
' '\[R-58\] line 1: '
script_form old "another shell" usr/bin/ink-sync "$B" '#!/bin/sh
' '\[R-58\] line 1: '
script_form old "no first line" usr/bin/ink-ssh-load "$B" '' '\[R-58\] line 1: '
script_form old "a program for python to run" $E/battery '#!/usr/bin/env python3
' '#!/usr/bin/python3 -cimport os
' '\[R-58\] line 1: '
script_form old "a sourced file given a first line" etc/profile.d/ink-ssh.sh '# the user' "$B# the user" '\[R-58\] a file listed as only sourced'
script_form old "a locale where the second byte of a character is a backslash" $E/launch "$R" "LC_ALL=zh_CN.gb18030
$CUT$R" '\[R-59\] line [0-9]+: LC_ in a form'
script_form old "the same by LANG and export" $E/dash 'got=0
' "export LANG=zh_CN.gb18030
${CUT}got=0
" '\[R-59\] line [0-9]+: LANG in a form'
script_form old "the same by read" $E/launch "$R" "read -r LC_CTYPE <<<zh_CN.gb18030
$CUT$R" '\[R-59\] line [0-9]+: LC_ in a form'
script_form old "a locale in a script that only this rule reads" $E/power "$B" "${B}LC_ALL=zh_CN.gb18030
" '\[R-59\] line 2: '
script_form old "the locale of one command" $E/audio 'LC_ALL=C awk' 'LC_ALL=fr_FR awk' '\[R-59\] line [0-9]+: LC_ in a form'
script_form old "a locale in a sourced file" etc/profile.d/ink-ssh.sh '# the user' 'export LC_ALL=zh_CN.gb18030
# the user' '\[R-59\] line 1: '
script_form old "a locale given to what a python script starts" usr/bin/ink-lock 'import glob, json, os, re, shlex, subprocess, sys
' 'import glob, json, os, re, shlex, subprocess, sys
os.environ["LC_ALL"] = "zh_CN.gb18030"
' '\[R-59\] line [0-9]+: LC_ in a form'
script_form old "the same, its name by an escape" usr/bin/ink-lock 'import glob, json, os, re, shlex, subprocess, sys
' 'import glob, json, os, re, shlex, subprocess, sys
os.environ["LC\x5fALL"] = "zh_CN.gb18030"
' '\[R-59\] line [0-9]+: the name of a locale variable written in pieces'
# the reproduction M-1 runs its hidden line where that locale is installed; M-2 runs the other file. With no
# runtime folder, launch starts no application (R-54) when the hidden line does not run.
fresh_converted
if locale -a 2>/dev/null | grep -qix 'zh_CN\.gb18030'; then
    edit "$(S launch)" "$R" "LC_ALL=zh_CN.gb18030
$CUT$R"
    if [[ $(XDG_RUNTIME_DIR='' "$(S launch)" terminal 'echo HIDDEN-RAN; exit') == HIDDEN-RAN ]]; then ok "the locale's reproduction runs its hidden line"
    else no "the locale's reproduction does not run its hidden line, so it shows nothing"; fi
else echo "  SKIPPED: the locale zh_CN.gb18030 is not installed here, so its reproduction is not run"; fi
fresh_converted
printf 'echo OTHER-RAN\n' >"$tmp/other"
edit "$(S launch)" "$B" "#!/bin/bash $tmp/other
"
if [[ $("$(S launch)" x) == OTHER-RAN ]]; then ok "the first line's reproduction runs the other file"
else no "the first line's reproduction does not run the other file, so it shows nothing"; fi
# finding L-1 of the re-check T-25: spellings that the reader of shell text does not read
script_form old "eval in \$'...'" $E/launch "$R" "\$'eval' \"\$2\"
$R" "\\[R-31\\] line [0-9]+: a \\$ just before a quote"
script_form old "eval after a quote in \$'...'" $E/launch "$R" ": \$'\\'' ; eval \"\$2\" #'
$R" "\\[R-31\\] line [0-9]+: a \\$ just before a quote"
script_form old "eval by an alias" $E/dash 'got=0
' 'shopt -s expand_aliases
alias ok=eval
ok "$2"
got=0
' '\[R-31\] line [0-9]+: an alias'
script_form old "eval hidden by a here-document" $E/launch "$R" "cat <<E
'
E
eval \"\$2\"
$R" '\[R-31\] line [0-9]+: a here-document'
# finding L-2: a widget's path that goes on from the scripts' folder
fresh_converted
edit "$(Y)" '{builtin ? "~/.config/eww/scripts/launch ${id}" :' '{builtin ? "~/.config/eww/scripts/../../../../../usr/bin/alacritty" :'
judge_form old "eww.yuck: a program through the scripts' folder" 'in widget dock-item: \[R-57\] it starts ~/\.config/eww/scripts/\.\./'
fresh_converted
edit "$(S launch)" 'exec setsid -f alacritty' 'command alacritty'
judge_form - "launch: an application by command" 'scripts/launch: \[R-57\] command alacritty: '

case_ files-read
# finding L-4 of the re-check T-25: which files are taken for scripts of the session, each kind by one that is refused
new_file() {   # new_file WHAT FILE MODE TEXT(printf) PATTERN
    fresh_converted
    mkdir -p "$(dirname "$tmp/r/$SYS/$2")"
    # shellcheck disable=SC2059 # the text is a format, for its escapes
    printf "$4" >"$tmp/r/$SYS/$2"
    chmod "$3" "$tmp/r/$SYS/$2"
    check converted --strict
    refused "$1" "$SYS/$2: $5"
}
for x in sh bash fish py; do new_file "a file named .$x, elsewhere" "etc/more/x.$x" 0644 '# x\n' '\[R-58\] line 1: .* is listed in SOURCED_FILES of check-look\.py'; done
new_file "a file that may be executed, elsewhere" usr/libexec/x 0755 'x\n' '\[R-58\] line 1: '
new_file "a file that begins with #!, elsewhere" usr/libexec/x 0644 '#!/bin/sh\n' '\[R-58\] line 1: '
new_file "a file that begins with #! after a byte order mark" usr/libexec/x 0644 '\xef\xbb\xbf#!/bin/bash\n' '\[R-56\] line 1: a byte order mark'
new_file "a file of usr/bin with no sign of a script" usr/bin/x 0644 'x\n' '\[R-58\] line 1: '
new_file "a file of the scripts' folder with no sign of a script" $E/x 0644 'x\n' '\[R-58\] line 1: '
new_file "a sourced file that may be executed" etc/profile.d/ink-ssh.sh 0755 '# x\n' '\[R-58\] a file listed as only sourced'
fresh_converted
mkdir -p "$tmp/r/$SYS/etc/more"; echo 'LANG=x' >"$tmp/r/$SYS/etc/more/x.conf"
check converted --strict
accepted "a configuration file, which is not a script"

case_ ffi-declaration
# finding L-4 of the re-check T-7: the foreign-function exception holds types only in a symbol's declaration
fresh_converted
edit "$(S apps)" '        info = new(name.encode("utf-8"))' '        t = ctypes.c_void_p
        t.from_address(0)
        info = new(name.encode("utf-8"))'
check converted
refused "a ctypes type bound to a name" 'scripts/apps: \[R-31\] line [0-9]+: ctypes\.c_void_p outside the declaration'
fresh_converted
edit "$(S apps)" 'get.restype, get.argtypes = ctypes.c_char_p, [ctypes.c_void_p]' 'get.restype, get.argtypes = os.fsdecode, [ctypes.c_void_p]'
check converted
refused "a callable restype" 'scripts/apps: \[R-31\] line [0-9]+: get\.restype given something else than a declaration'
fresh_converted
edit "$(S apps)" 'new.restype, new.argtypes = ctypes.c_void_p, [ctypes.c_char_p]' 'new.restype, new.argtypes = ctypes.c_void_p, [Unknown]'
check converted
refused "a class in argtypes (its from_param would be called)" 'scripts/apps: \[R-31\] line [0-9]+: new\.argtypes given something else than a declaration'
fresh_converted
edit "$(S apps)" 'gio = ctypes.CDLL("libgio-2.0.so.0")' 'gio = ctypes.PyDLL("libgio-2.0.so.0")'
check converted
refused "another loader of the library" 'scripts/apps: \[R-31\] line [0-9]+: ctypes\.PyDLL, which the check does not allow'

case_ arithmetic
# R-46: the rule's own run on the repository, then a guard removed from each corrected script
arith() { rc=0; python3 -I "$here/check-look.py" --root "$tmp/a" arithmetic >"$tmp/out" 2>&1 || rc=$?; }
SF=build_files/system_files
rm -rf "$tmp/a" && mkdir -p "$tmp/a/build_files" && cp -r "$root/$SF" "$tmp/a/$SF"
arith
accepted "the session's shell scripts as they are"
if grep -q "stated limit (feature 0009 R-46)" "$tmp/out"; then ok "the rule prints its stated limit"; else no "no stated limit for R-46"; fi
if grep -q "stated limit (feature 0009 R-46): .*only sourced (SOURCED_FILES) are not judged" "$tmp/out"; then ok "and that sourced files are not judged"; else no "sourced files not named in the limit for R-46"; fi
ln -s nowhere "$tmp/a/$SF/etc/skel/.config/eww/scripts/extra"
arith
refused "a link that leads nowhere, by the rule on arithmetic too" 'scripts/extra: \[R-56\] not a regular file'
for spec in "etc/skel/.config/eww/scripts/winpill|    signed_digits_only ox oy tx ty || { hide; return; }" \
            "etc/skel/.config/eww/scripts/winpill|    digits_only tw tl || { hide; return; }" \
            "etc/skel/.config/eww/scripts/winpill|    signed_digits_only ux uy || { hide; return; }" \
            "etc/skel/.config/eww/scripts/wslayout|        digits_only aw ah || exit 0   # no size to place the picker in" \
            "etc/skel/.config/eww/scripts/dash|    digits_only w h || { w=1; h=0; }   # a size that is not digits: the landscape layout" \
            "etc/skel/.config/eww/scripts/screens|    digits_only n || n=0" \
            "etc/skel/.config/eww/scripts/notifs|        digits_only marker || marker=0" \
            "etc/skel/.config/eww/scripts/ewwguard|    digits_only n || n=0" \
            "usr/bin/ink-layout|    digits_only idx || { echo \"?\"; return; }" \
            "usr/bin/ink-scratch|        digits_only hidden || hidden=0" \
            "usr/bin/ink-screenshot|digits_only delay || delay=0"; do
    f=${spec%%|*}; line=${spec#*|}
    rm -rf "$tmp/a" && mkdir -p "$tmp/a/build_files" && cp -r "$root/$SF" "$tmp/a/$SF"
    edit "$tmp/a/$SF/$f" "$line
" ""
    arith
    refused "the guard taken out of $f" "$SF/$f: \[R-46\] line [0-9]+: .* without digits_only in between"
done
# R-58 (plan 0009 T-26): a first line of another form takes no script out of this rule
UNCHECKED='zq() { local v; v=$(swaymsg -t get_outputs); echo $((v + 1)); }
'
for first in '#!/bin/bash' '#!/usr/bin/env -S bash' '#!/bin/bash -e' '#!/bin/dash'; do
    rm -rf "$tmp/a" && mkdir -p "$tmp/a/build_files" && cp -r "$root/$SF" "$tmp/a/$SF"
    edit "$tmp/a/$SF/etc/skel/.config/eww/scripts/audio" '#!/bin/bash
' "$first
$UNCHECKED"
    arith
    if [[ $first == '#!/bin/bash' ]]; then refused "unchecked arithmetic under $first" 'scripts/audio: \[R-46\] line [0-9]+: '
    else refused "unchecked arithmetic under $first" 'scripts/audio: \[R-58\] line 1: '; fi
done
rm -rf "$tmp/a" && mkdir -p "$tmp/a/build_files" && cp -r "$root/$SF" "$tmp/a/$SF"
# the first occurrence is digits_only's own definition (signed_digits_only's holds the same text, after it)
edit "$tmp/a/$SF/etc/skel/.config/eww/scripts/winpill" 'digits_only() { local v; for v; do case ${!v-} in' 'digits_only() { local v; for v; do case ${v-} in' 1
arith
refused "the guard's definition weakened" 'winpill: \[R-46\] line [0-9]+: digits_only without its definition, exactly'
rm -rf "$tmp/a" && mkdir -p "$tmp/a/build_files" && cp -r "$root/$SF" "$tmp/a/$SF"
edit "$tmp/a/$SF/etc/skel/.config/eww/scripts/winpill" "''|-|?*-*|*[!-0123456789]*)" "''|-|*[!-0123456789]*)"
arith
refused "the signed guard's definition weakened (a minus anywhere)" 'winpill: \[R-46\] line [0-9]+: signed_digits_only without its definition, exactly'
rm -rf "$tmp/a" && mkdir -p "$tmp/a/build_files" && cp -r "$root/$SF" "$tmp/a/$SF"
edit "$tmp/a/$SF/etc/skel/.config/eww/scripts/winpill" '    signed_digits_only ox oy tx ty || { hide; return; }' '    signed_digits_only ox oy tx ty tw tl || { hide; return; }'
edit "$tmp/a/$SF/etc/skel/.config/eww/scripts/winpill" '    digits_only tw tl || { hide; return; }
' ''
arith
accepted "a size checked by the signed guard (the check cannot tell a size from a coordinate: a stated limit)"
rm -rf "$tmp/a"

case_ game-pause
# feature 0017 R-27, R-29: the polls of the notification list and of the quick settings stop while `game` is true, and
# no other one does, the privacy indicator's least of all
pause_check() { python3 -I "$tmp/tools/real.py" --root "$tmp/r" game-pause >"$tmp/out" 2>&1; }
pause_refused() {   # pause_refused WHAT REASON: the check fails on the edited copy and says REASON
    if pause_check; then no "$1: accepted"
    elif grep -qF -- "$2" "$tmp/out"; then ok "$1: refused"
    else no "$1: refused for another reason: $(tr '\n' ' ' <"$tmp/out")"; fi
}
fresh
if pause_check; then ok "eww.yuck as it is: accepted"; else no "eww.yuck as it is: $(tr '\n' ' ' <"$tmp/out")"; fi
for name in priv clock bat sink src; do
    fresh; edit "$(Y)" "(defpoll $name " "(defpoll $name :run-while {!game} "
    if [[ $name == priv ]]; then pause_refused "the privacy indicator given the pause" "priv must have no :run-while"
    else pause_refused "the poll '$name' given the pause" "the poll '$name' must not stop in a game"; fi
done
fresh; edit "$(Y)" "(defpoll priv " "(defpoll priv :run-while {vol_pop} "
pause_refused "the privacy indicator given any condition" "priv must have no :run-while"
for name in nt qs; do
    fresh; edit "$(Y)" "(defpoll $name :interval \"$([[ $name == nt ]] && echo 2s || echo 3s)\" :run-while {!game}" \
        "(defpoll $name :interval \"2s\""
    pause_refused "the poll '$name' without the pause" "the poll '$name' must have :run-while {!game}"
done
fresh; edit "$(Y)" '(defpoll nt :interval "2s" :run-while {!game}' '(defpoll nt :interval "2s" :run-while {game}'
pause_refused "the pause inverted" "the poll 'nt' must have :run-while {!game}"
fresh; edit "$(Y)" '(defvar game false)' '(defvar game true)'
pause_refused "a session that starts in a game" "(defvar game false)"

case_ arithmetic-on-window-manager-output
# R-46: the two scripts that split the window manager's output into fields, run with an output whose name holds a space
# and an arithmetic subscript that would create a marker file; the window manager, eww and the screens script are stubs
wm_run() {   # wm_run SCRIPT ARG: the script of $2 (a checkout's scripts folder) run on the stubs; rc in $rc
    local scripts=$1 arg=$2
    rm -rf "$tmp/w" && mkdir -p "$tmp/w/bin" "$tmp/w/run" "$tmp/w/s"
    cp "$scripts/winpill" "$scripts/wslayout" "$tmp/w/s/"
    printf '#!/bin/sh\nexit 0\n' >"$tmp/w/s/screens"
    printf '#!/bin/sh\nexit 0\n' >"$tmp/w/bin/eww"
    cat >"$tmp/w/bin/swaymsg" <<EOF
#!/bin/sh
case "\$*" in
    *get_tree*) cat "$tmp/w/tree.json" ;;
    *get_outputs*) cat "$tmp/w/outputs.json" ;;
    *get_workspaces*) exit 1 ;;
esac
EOF
    chmod +x "$tmp/w/bin/eww" "$tmp/w/bin/swaymsg" "$tmp/w/s/screens"
    name="x 1 2 3 4 a[\$(>$tmp/w/marker)]"
    python3 -I -c 'import json, sys
name, d = sys.argv[1], sys.argv[2]
leaf = {"pid": 1, "focused": True, "name": "t", "app_id": "a", "fullscreen_mode": 0, "layout": "none", "nodes": [],
        "deco_rect": {"x": 0, "y": 0, "width": 100, "height": 20}, "rect": {"x": 0, "y": 0}}
ws = {"type": "workspace", "layout": "tabbed", "focused": False, "rect": {"x": 0, "y": 0}, "nodes": [leaf]}
out = {"type": "output", "name": name, "rect": {"x": 0, "y": 0}, "focused": False, "nodes": [ws]}
json.dump({"nodes": [out]}, open(d + "/tree.json", "w"))
json.dump([{"name": "x a[$(>" + d + "/marker)]", "focused": True, "active": True, "rect": {"width": 1920, "height": 1080}}],
          open(d + "/outputs.json", "w"))' "$name" "$tmp/w"
    rc=0
    (cd "$tmp/w" && PATH="$tmp/w/bin:$PATH" XDG_RUNTIME_DIR="$tmp/w/run" timeout 20 bash "$tmp/w/s/$3" "$arg" >/dev/null 2>&1) || rc=$?
}
for script in winpill wslayout; do
    arg=show; [[ $script == wslayout ]] && arg=pop
    wm_run "$root/$EWW/scripts" "$arg" "$script"
    if [[ -e $tmp/w/marker ]]; then no "$script $arg ran the subscript of an output name holding a space"
    else ok "$script $arg: an output name holding a space runs nothing (status $rc)"; fi
done
if [[ -n ${OLD_SCRIPTS:-} ]]; then   # the same on the scripts before plan 0009 T-8, to see the test fail there
    for script in winpill wslayout; do
        arg=show; [[ $script == wslayout ]] && arg=pop
        wm_run "$OLD_SCRIPTS" "$arg" "$script"
        if [[ -e $tmp/w/marker ]]; then ok "before T-8: $script $arg ran the subscript (the defect this case guards)"
        else no "before T-8: $script $arg did not run the subscript, so this case shows nothing"; fi
    done
fi
rm -rf "$tmp/w"

case_ eww-build-applies-each-patch
# the build's script must apply the late-answer patch (finding 0014): `eww-build` on a copy of the files it reads
mkdir -p "$tmp/e/build_files"
cp "$root/Containerfile" "$tmp/e/"
cp -r "$root/build_files/build.sh" "$root/build_files/build-eww.sh" "$root/build_files/patches" "$tmp/e/build_files/"
eww_build() { rc=0; python3 -I "$here/check-look.py" --root "$tmp/e" eww-build >"$tmp/out" 2>&1 || rc=$?; }
eww_build
accepted "the repository's build of the widget program"
edit "$tmp/e/build_files/build-eww.sh" ' "$EWW_ANSWER_PATCH"' ''
eww_build
refused "the late-answer patch not applied" 'no line that applies [$]EWW_ANSWER_PATCH'

echo
if ((failures)); then
    echo "$failures assertion(s) failed"
    exit 1
fi
echo "all assertions passed"
