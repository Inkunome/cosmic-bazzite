#!/usr/bin/env python3
"""Static checks of the Pixel Guild look (docs/specs/0001-pixel-guild-look.md, "Acceptance"), driven by check-look.sh.

Nothing here renders anything: the checks read the files. Each subcommand prints what it checked and exits 1 with the
reasons on failure.

  check-look.py --root DIR colours            no colour literal in eww.scss / eww.yuck, no radius, no gap/clip-path/...
  check-look.py --root DIR tokens             _tokens.scss holds exactly the spec's table
  check-look.py --root DIR yuck --base REF    eww.yuck: balanced, widgets defined and used, windows kept, icons resolved
  check-look.py --root DIR svg                every icon on its grid, whole coordinates, token colours only
  check-look.py --root DIR sway --base REF    bindings identical to REF apart from the removals listed in
                                              BINDING_REMOVALS, no blur, square corners, no layer effects
  check-look.py --root DIR palette            no old palette value left under etc/skel/.config
  check-look.py --root DIR copied             colours copied into sway, mako, fuzzel, swaylock, the terminal, zellij
  check-look.py --root DIR keys               every key of swaylock, mako, fuzzel and the sway look section is known
  check-look.py --root DIR commands --base REF  the :on... commands of eww.yuck are the same as REF's, apart from the
                                              changes listed in COMMAND_CHANGES
  check-look.py --root DIR variables          every name read by an eww.yuck expression is defined
  check-look.py --root DIR shell-commands [--strict]
                                              no :on... command of eww.yuck holds a placeholder or reads more than the
                                              fields declared safe, and the launcher's scripts hand no value built at
                                              run time to a shell or the window manager; no script of the session holds
                                              a byte that makes the program that runs it read something else, has a first
                                              line that is not listed, or sets a locale other than C or UTF-8; no widget
                                              starts an application that its time limit stops (feature 0009; a
                                              self-test runs first; --strict: nothing pending)
  check-look.py --root DIR game-pause         in a game the polls of nt and qs stop, priv and the others go on
  check-look.py --root DIR eww-build          the widget program comes from no package repository: built in its own
                                              stage from a pinned commit, a checked digest, both patches, --locked
                                              (a self-test runs first)
  check-look.py png-size FILE W H             the PNG's size
"""
import argparse
import ast
import os
import re
import struct
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET

SKEL = "build_files/system_files/etc/skel/.config"
EWW = SKEL + "/eww"
SWAY = SKEL + "/sway/config"

# the spec's table, dark theme of the pixel register (inkunome-design tokens.json at 7fe3a1f, plus the spec's extras)
TOKENS = {
    "bg": "#150F28",
    "surface": "#20173A",
    "sunken": "#0C0818",
    "fg": "#F3ECFF",
    "muted": "#A99BC9",
    "line": "#4A3B7A",
    "accent": "#FF7AA8",
    "on-accent": "#150F28",
    "accent-tint": "#3A1630",
    "px-body": "#7B66C8",
    "px-highlight": "#B8A9F0",
    "gold": "#F2B84B",
    "warn": "#F2B84B",
    "warn-tint": "#33270C",
    "bad": "#FF8A80",
    "ok": "#6FD6A0",
    "info": "#A9B8FF",
}

OLD_PALETTE = ["1c1424", "2a1d36", "5b4570", "f6eaf4", "b9a3c4", "c8a2f0", "ff9ccf", "ff8fc4", "e0566f", "ffd1e6",
               "f0d4ff", "ffc8e2"]

CSS_COLOUR_NAMES = set("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue
chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey
darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray
darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen
fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen
lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime
limegreen linen magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue
mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite navy oldlace olive
olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum
powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver
skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white
whitesmoke yellow yellowgreen transparent currentcolor
""".split())

# eww 0.6 built-in widgets, and the forms that are not widgets
BUILTINS = {
    "box", "centerbox", "label", "button", "eventbox", "image", "scale", "progress", "calendar", "scroll", "input",
    "systray", "circular-progress", "for", "revealer", "overlay", "stack", "transform", "graph", "checkbox",
    "combo-box-text", "expander", "color-button", "color-chooser", "literal", "tooltip", "geometry",
}
TOP_FORMS = {"defwidget", "defwindow", "defvar", "defpoll", "deflisten", "include"}

# where the data-driven icon names of eww.yuck come from (expression -> source); anything else must be a literal
ICON_DATA = {"bat.icon": "battery", "d.icon": "battery"}

GRIDS = {"vine-bottom": (48, 12), "panel-frame": (28, 28)}
# the panel frame carries the panels' translucent fill: its paths may say fill-opacity, which must be $widget-alpha
TRANSLUCENT_ICONS = {"panel-frame"}
# every floating panel (a box of class "pop") takes its notched frame from this inline style (eww.scss cannot: eww loads
# the stylesheet as text, so a relative url() there does not resolve)
PANEL_STYLE = "border-image-source: url('${EWW_CONFIG_DIR}/icons/panel-frame.svg');"
ROOT_ATTRS = {"width", "height", "viewBox", "shape-rendering"}
NS = "{http://www.w3.org/2000/svg}"

errors = []


def err(msg):
    errors.append(msg)


def finish(what):
    if errors:
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)
    print(f"  ok: {what}")


def read(root, rel):
    """The text of a file, its line ends as they are (newline=""): no carriage return is turned into a line feed that
    the program which reads the file does not see there."""
    with open(os.path.join(root, rel), encoding="utf-8", newline="") as f:
        return f.read()


def git_show(root, ref, rel):
    try:
        return subprocess.run(["git", "-C", root, "show", f"{ref}:{rel}"], capture_output=True, text=True,
                              check=True).stdout
    except subprocess.CalledProcessError as e:
        print(f"  cannot read {rel} at {ref}: {e.stderr.strip()} (set BASE_REF)", file=sys.stderr)
        sys.exit(1)


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


# ── 2. colours ──
def strip_css_comments(text):
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def declarations(css):
    for m in re.finditer(r"([A-Za-z-]+)\s*:\s*([^;{}]+);", css):
        yield m.group(1).lower(), m.group(2)


def colour_names_in(value):
    # quoted strings (font names) and Sass variables ($gold is a token, not the CSS colour name) are not colours
    value = re.sub(r"\"[^\"]*\"|'[^']*'|\$[A-Za-z0-9_-]+", " ", value)
    return [w for w in re.findall(r"[A-Za-z]+", value) if w.lower() in CSS_COLOUR_NAMES]


def literal_scan(text, where):
    for m in re.finditer(r"#[0-9A-Fa-f]{3,8}\b", text):
        err(f"{where}:{line_of(text, m.start())}: colour literal {m.group(0)}")
    for m in re.finditer(r"\b(rgba?|hsla?)\(", text, flags=re.I):
        err(f"{where}:{line_of(text, m.start())}: colour function {m.group(0)}")


def cmd_colours(root):
    scss = read(root, EWW + "/eww.scss")
    literal_scan(scss, "eww.scss")
    css = strip_css_comments(scss)
    for prop, value in declarations(css):
        for name in colour_names_in(value):
            err(f"eww.scss: colour name '{name}' in '{prop}: {value.strip()}'")
        if prop == "border-radius" and value.strip() not in ("0", "0px"):
            err(f"eww.scss: border-radius {value.strip()}")
        if prop in ("gap", "display", "clip-path"):
            err(f"eww.scss: '{prop}' is not GTK 3 CSS")
    if re.search(r"\bvar\(", css):
        err("eww.scss: var( is not GTK 3 CSS")
    if re.search(r"clip-path", css):
        err("eww.scss: clip-path is not GTK 3 CSS")
    yuck = read(root, EWW + "/eww.yuck")
    literal_scan(yuck, "eww.yuck")
    for m in re.finditer(r':style\s+"([^"]*)"', yuck):
        for prop, value in declarations(m.group(1) if m.group(1).rstrip().endswith(";") else m.group(1) + ";"):
            for name in colour_names_in(value):
                err(f"eww.yuck:{line_of(yuck, m.start())}: colour name '{name}' in :style")
    finish("no colour literal or name in eww.scss and eww.yuck; no radius, gap, clip-path, display or var()")


# ── 3. tokens ──
def cmd_tokens(root):
    text = read(root, EWW + "/_tokens.scss")
    found = {}
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("//"):
            continue
        a = re.fullmatch(r"\$(widget-alpha|block-alpha):\s*([0-9.]+);", s)
        if a:
            if a.group(1) in found:
                err(f"_tokens.scss:{n}: {a.group(1)} defined twice")
            found[a.group(1)] = a.group(2)
            if not (re.fullmatch(r"0?\.\d+|1(\.0+)?", a.group(2)) and 0 < float(a.group(2)) <= 1):
                err(f"_tokens.scss:{n}: ${a.group(1)} {a.group(2)} is not a number in (0, 1]")
            continue
        m = re.fullmatch(r"\$([a-z-]+):\s*(#[0-9A-Fa-f]{6});", s)
        if not m:
            err(f"_tokens.scss:{n}: not a token line: {s}")
            continue
        if m.group(1) in found:
            err(f"_tokens.scss:{n}: {m.group(1)} defined twice")
        found[m.group(1)] = m.group(2)
    for k, v in TOKENS.items():
        if found.get(k) != v:
            err(f"_tokens.scss: ${k} is {found.get(k)}, the spec says {v}")
    for k in ("widget-alpha", "block-alpha"):
        if k not in found:
            err(f"_tokens.scss: no ${k} (a value of the widgets' translucency)")
    for k in found.keys() - TOKENS.keys() - {"widget-alpha", "block-alpha"}:
        err(f"_tokens.scss: ${k} is not in the spec's table")
    finish(f"_tokens.scss holds exactly the {len(TOKENS)} values of the table, $widget-alpha and $block-alpha")


# ── 4. yuck ──
class YuckError(Exception):
    pass


def scan_quoted(src, i):
    """src[i] is a quote; return the index of the closing quote. `${...}` inside is skipped as an expression."""
    q = src[i]
    j = i + 1
    while j < len(src):
        c = src[j]
        if c == "\\":
            j += 2
            continue
        if c == q:
            return j
        if src.startswith("${", j):
            j = scan_expr(src, j + 1) + 1
            continue
        if c == "\n" and q == "'":
            raise YuckError(f"line {line_of(src, i)}: unterminated ' string")
        j += 1
    raise YuckError(f"line {line_of(src, i)}: unterminated string")


def scan_expr(src, i):
    """src[i] is '{'; return the index of the matching '}'."""
    depth = 0
    j = i
    while j < len(src):
        c = src[j]
        if c in "\"'":
            j = scan_quoted(src, j) + 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    raise YuckError(f"line {line_of(src, i)}: unterminated {{ expression")


def tokenize(src):
    toks = []
    i = 0
    while i < len(src):
        c = src[i]
        if c == ";":
            i = src.find("\n", i)
            i = len(src) if i < 0 else i
        elif c in "()[]":
            toks.append((c, c, i))
            i += 1
        elif c == '"':
            j = scan_quoted(src, i)
            toks.append(("str", src[i + 1:j], i))
            i = j + 1
        elif c == "{":
            j = scan_expr(src, i)
            toks.append(("expr", src[i + 1:j], i))
            i = j + 1
        elif c == "}":
            raise YuckError(f"line {line_of(src, i)}: '}}' without '{{'")
        elif c.isspace():
            i += 1
        else:
            m = re.match(r"[^\s()\[\]\"{};]+", src[i:])
            toks.append(("sym", m.group(0), i))
            i += len(m.group(0))
    return toks


def parse(src):
    """A list of top-level forms; a form is ('list'|'vec', [items], pos), an item is a form or a token."""
    stack = [("top", [], 0)]
    closers = {")": "(", "]": "["}
    for kind, text, pos in tokenize(src):
        if kind in ("(", "["):
            stack.append(("list" if kind == "(" else "vec", [], pos))
        elif kind in (")", "]"):
            if len(stack) == 1:
                raise YuckError(f"line {line_of(src, pos)}: '{kind}' without an opening")
            form = stack.pop()
            if (form[0] == "list") != (closers[kind] == "("):
                raise YuckError(f"line {line_of(src, pos)}: '{kind}' closes a '{'(' if form[0] == 'list' else '['}'")
            stack[-1][1].append(form)
        else:
            stack[-1][1].append((kind, text, pos))
    if len(stack) != 1:
        raise YuckError(f"line {line_of(src, stack[-1][2])}: '(' never closed")
    return stack[0][1]


def is_form(x):
    return x[0] in ("list", "vec")


def head(form):
    items = form[1]
    if form[0] == "list" and items and not is_form(items[0]) and items[0][0] == "sym":
        return items[0][1]
    return None


def walk(form):
    yield form
    for x in form[1]:
        if is_form(x):
            yield from walk(x)


def kwargs(form):
    """The :key value pairs of a call (items after the head)."""
    out = {}
    items = form[1][1:]
    i = 0
    while i < len(items):
        x = items[i]
        if not is_form(x) and x[0] == "sym" and x[1].startswith(":"):
            out[x[1][1:]] = items[i + 1] if i + 1 < len(items) else None
            i += 2
        else:
            i += 1
    return out


def defs(forms, kind):
    """name -> (params, form) for defwidget / defwindow."""
    out = {}
    for f in forms:
        if is_form(f) and head(f) == kind:
            name = f[1][1][1]
            params = []
            if len(f[1]) > 2 and is_form(f[1][2]) and f[1][2][0] == "vec":
                params = [t[1] for t in f[1][2][1]]
            out[name] = (params, f)
    return out


def battery_icons(root):
    src = read(root, EWW + "/scripts/battery")
    tree = ast.parse(src)
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "icon"]
    if not fn:
        err("scripts/battery: no icon() function to read the icon names from")
        return set()
    ns = {}
    exec(compile(ast.Module(body=fn, type_ignores=[]), "battery", "exec"), ns)
    names = {ns["icon"](p, s) for p in range(0, 101)
             for s in ("charging", "pending-charge", "discharging", "fully-charged", "pending-discharge", "unknown")}
    in_fstring = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in in_fstring \
                and re.fullmatch(r"battery-[a-z0-9-]+", n.value):
            names.add(n.value)
    return names


def builtin_dock_ids(root):
    src = read(root, EWW + "/scripts/apps")
    m = re.search(r"^BUILTIN\s*=\s*(\{.*?\})", src, flags=re.M)
    if not m:
        err("scripts/apps: no BUILTIN table to read the built-in dock ids from")
        return set()
    return set(ast.literal_eval(m.group(1)))


def cmd_yuck(root, base):
    src = read(root, EWW + "/eww.yuck")
    try:
        forms = parse(src)
    except YuckError as e:
        err(f"eww.yuck: {e}")
        finish("")
    widgets = defs(forms, "defwidget")
    windows = defs(forms, "defwindow")
    used = set()
    calls = {}
    for top in forms:
        if not is_form(top):
            err(f"eww.yuck:{line_of(src, top[2])}: stray token at top level: {top[1]}")
            continue
        h = head(top)
        if h not in TOP_FORMS:
            err(f"eww.yuck:{line_of(src, top[2])}: unknown top-level form {h}")
            continue
        if h not in ("defwidget", "defwindow"):
            continue
        body = top[1][3:] if h == "defwidget" else top[1][2:]
        for x in body:
            if not is_form(x):
                continue
            for f in walk(x):
                w = head(f)
                if f[0] != "list":
                    continue
                if w is None:
                    err(f"eww.yuck:{line_of(src, f[2])}: a list without a widget name")
                elif w in widgets:
                    used.add(w)
                    calls.setdefault(w, []).append(f)
                elif w not in BUILTINS:
                    err(f"eww.yuck:{line_of(src, f[2])}: widget '{w}' is not defined")
    for w, (params, f) in widgets.items():
        if w not in used:
            err(f"eww.yuck:{line_of(src, f[2])}: widget '{w}' is defined and never used")
        required = {p for p in params if not p.startswith("?")}
        known = {p.lstrip("?") for p in params}
        for c in calls.get(w, []):
            given = set(kwargs(c))
            if required - given:
                err(f"eww.yuck:{line_of(src, c[2])}: ({w}) misses {sorted(required - given)}")
            if given - known:
                err(f"eww.yuck:{line_of(src, c[2])}: ({w}) has unknown {sorted(given - known)}")

    # the windows the scripts open by name: same names and arguments as on the base branch
    try:
        old_windows = {n: p for n, (p, _) in defs(parse(git_show(root, base, EWW + "/eww.yuck")), "defwindow").items()}
    except YuckError as e:
        err(f"eww.yuck at {base}: {e}")
        old_windows = {}
    new_windows = {n: p for n, (p, _) in windows.items()}
    for n, params in sorted(old_windows.items()):
        if new_windows.get(n) != params:
            err(f"eww.yuck: window {n} {params} of {base} is gone or changed ({new_windows.get(n)}); the scripts open it by name")

    # icons the file can produce
    sources = {"battery": battery_icons(root)}
    referenced = set()

    def resolve(expr, widget):
        """The values an expression can take: a param of `widget` (its call sites) or a known data source."""
        expr = expr.strip()
        if widget and expr in widgets[widget][0]:
            vals = set()
            for c in calls.get(widget, []):
                arg = kwargs(c).get(expr)
                if arg is None or is_form(arg):
                    err(f"eww.yuck:{line_of(src, c[2])}: ({widget}) :{expr} cannot be resolved to icon names")
                elif arg[0] in ("str", "sym"):
                    vals.add(arg[1])
                else:
                    vals |= resolve(arg[1], None)
            return vals
        if expr in ICON_DATA:
            return sources[ICON_DATA[expr]]
        # a choice between parameters (data.muted ? mutedicon : icon): the union of what each one can be
        mentioned = [p for p in (widgets[widget][0] if widget else []) if re.search(rf"(?<![\w.]){re.escape(p)}(?![\w.])", expr)]
        if mentioned and re.fullmatch(r"[\w.\s?:!=<>&|()]+", expr):
            vals = set()
            for p in mentioned:
                vals |= resolve(p, widget)
            return vals
        err(f"eww.yuck: icon name from '{expr}' has no known source (add it to ICON_DATA in check-look.py)")
        return set()

    for top in forms:
        if head(top) != "defwidget" and head(top) != "defwindow":
            continue
        widget = top[1][1][1] if head(top) == "defwidget" else None
        for f in walk(top):
            for tok in f[1]:
                if is_form(tok) or tok[0] not in ("str", "expr") or "/icons/" not in tok[1]:
                    continue
                text = tok[1]
                if tok[0] == "expr" and re.search(r'/icons/"\s*\+', text):
                    strings = re.findall(r'"((?:[^"\\]|\\.)*)"', text)
                    names = {s for s in strings if re.fullmatch(r"[a-z0-9-]+", s)}
                    if not names:
                        err(f"eww.yuck:{line_of(src, tok[2])}: cannot read the icon names of {text}")
                    referenced |= names
                    continue
                for m in re.finditer(r"/icons/([a-z0-9-]*)(?:\$\{([^}]*)\})?([a-z0-9-]*)\.svg", text):
                    pre, var, post = m.groups()
                    if var is None:
                        referenced.add(pre)
                    else:
                        referenced |= {pre + v + post for v in resolve(var, widget)}
                if not re.search(r"/icons/[^\"']*\.svg", text):
                    err(f"eww.yuck:{line_of(src, tok[2])}: an icon path without a .svg name: {text}")
    referenced |= builtin_dock_ids(root)

    # every floating panel has the notched frame: a box of class "pop" carries exactly PANEL_STYLE
    panels = 0
    for top in forms:
        for f in walk(top):
            if head(f) != "box":
                continue
            kw = kwargs(f)
            cls = kw.get("class")
            if cls is None or is_form(cls) or cls[0] != "str" or "pop" not in cls[1].split():
                continue
            panels += 1
            style = kw.get("style")
            if style is None or is_form(style) or style[1] != PANEL_STYLE:
                err(f"eww.yuck:{line_of(src, f[2])}: a .pop box without the panel frame's :style \"{PANEL_STYLE}\"")
    if not panels:
        err("eww.yuck: no .pop box found (the floating panels)")

    files = {f[:-4] for f in os.listdir(os.path.join(root, EWW, "icons")) if f.endswith(".svg")}
    for n in sorted(referenced - files):
        err(f"icon '{n}.svg' can be asked for by eww.yuck and does not exist")
    for n in sorted(files - referenced):
        err(f"icon '{n}.svg' exists and nothing references it")
    finish(f"eww.yuck parses ({len(widgets)} widgets, {len(windows)} windows, the windows of {base} kept, "
           f"{len(new_windows) - len(old_windows)} added); {len(referenced)} icon names resolved, all present, all {len(files)} files referenced; "
           f"{panels} panels carry the notched frame")


# ── 5. svg ──
def path_points(d, where):
    tokens = re.findall(r"[MmHhVvZz]|-?\d+(?:\.\d+)?|\S", d)
    pts = []
    x = y = sx = sy = 0
    i = 0

    def num():
        nonlocal i
        if i >= len(tokens) or not re.fullmatch(r"-?\d+(?:\.\d+)?", tokens[i]):
            raise ValueError(f"{where}: number expected in path at token {i}")
        t = tokens[i]
        i += 1
        if not re.fullmatch(r"-?\d+", t):
            raise ValueError(f"{where}: {t} is not a whole coordinate")
        return int(t)

    while i < len(tokens):
        c = tokens[i]
        i += 1
        if c == "M":
            x, y = num(), num()
            sx, sy = x, y
        elif c == "m":
            x, y = x + num(), y + num()
            sx, sy = x, y
        elif c == "H":
            x = num()
        elif c == "h":
            x += num()
        elif c == "V":
            y = num()
        elif c == "v":
            y += num()
        elif c in "Zz":
            x, y = sx, sy
        else:
            raise ValueError(f"{where}: '{c}' is not an axis-aligned path command")
        pts.append((x, y))
    return pts


def cmd_svg(root):
    colours = {v.upper() for v in TOKENS.values()}
    m = re.search(r"^\$widget-alpha:\s*([0-9.]+);", read(root, EWW + "/_tokens.scss"), flags=re.M)
    widget_alpha = m.group(1) if m else None
    folder = os.path.join(root, EWW, "icons")
    names = sorted(f for f in os.listdir(folder) if f.endswith(".svg"))
    for name in names:
        where = f"icons/{name}"
        try:
            svg = ET.parse(os.path.join(folder, name)).getroot()
        except ET.ParseError as e:
            err(f"{where}: not well-formed: {e}")
            continue
        if svg.tag != NS + "svg":
            err(f"{where}: the root is {svg.tag}, not svg")
            continue
        w, h = GRIDS.get(name[:-4], (12, 12))
        if svg.get("viewBox") != f"0 0 {w} {h}":
            err(f"{where}: viewBox {svg.get('viewBox')}, expected 0 0 {w} {h}")
        if svg.get("width") != str(w) or svg.get("height") != str(h):
            err(f"{where}: width/height {svg.get('width')}x{svg.get('height')}, expected {w}x{h}")
        if svg.get("shape-rendering") != "crispEdges":
            err(f"{where}: shape-rendering is not crispEdges")
        for a in set(svg.attrib) - ROOT_ATTRS:
            err(f"{where}: attribute {a} on svg")
        children = list(svg)
        if not children:
            err(f"{where}: empty")
        for el in children:
            if el.tag != NS + "path":
                err(f"{where}: element {el.tag.replace(NS, '')} (only path)")
                continue
            if list(el):
                err(f"{where}: a path with children")
            allowed = {"fill", "d", "fill-rule"} | ({"fill-opacity"} if name[:-4] in TRANSLUCENT_ICONS else set())
            for a in set(el.attrib) - allowed:
                err(f"{where}: attribute {a} on path")
            if "fill-opacity" in el.attrib and el.get("fill-opacity") != widget_alpha:
                err(f"{where}: fill-opacity {el.get('fill-opacity')} is not $widget-alpha {widget_alpha} (run "
                    "build_files/tools/pixel-panel-frame.py)")
            if (el.get("fill") or "").upper() not in colours:
                err(f"{where}: fill {el.get('fill')} is not a token colour")
            if el.get("fill-rule", "nonzero") not in ("nonzero", "evenodd"):
                err(f"{where}: fill-rule {el.get('fill-rule')}")
            try:
                for px, py in path_points(el.get("d") or "", where):
                    if not (0 <= px <= w and 0 <= py <= h):
                        err(f"{where}: point {px},{py} is off the {w}x{h} grid")
            except ValueError as e:
                err(str(e))
    finish(f"{len(names)} icons well-formed, on their grid, whole coordinates, token colours only")


# ── 6. sway ──
def binding_lines(text):
    return [l for l in text.splitlines() if re.match(r"\s*(bindsym|bindcode|mode)\b", l)]


# bindings removed on purpose (not a change of the look): (the mode, the line as written in the sway configuration,
# leading spaces aside). Feature 0009 R-6 (plan 0009 T-6): Return and keypad Enter in the launcher's two modes are left
# to the search field, whose own command hands its text to `apps run`; this binding read the results of whichever
# search finished last. A pair listed here drops that line from the base's lines once, and only inside that mode
# (finding L-6 of the re-check T-7): the same line anywhere else, or a second time, still has to be identical.
BINDING_REMOVALS = {
    (mode, line) for mode in ("launcher", "launcher-pinned")
    for line in ("bindsym Return exec ~/.config/eww/scripts/apps accept",
                 "bindsym KP_Enter exec ~/.config/eww/scripts/apps accept")
}


def binding_lines_in_modes(text):
    """(mode, line) for each line binding_lines keeps: the mode whose block holds it (`mode "x" {` ... `}`), or None."""
    out, mode = [], None
    for l in text.splitlines():
        m = re.match(r'\s*mode\s+"([^"]*)"\s*\{\s*$', l)
        if m:
            mode = m.group(1)
        elif mode is not None and re.match(r"\s*\}\s*$", l):
            mode = None
        if re.match(r"\s*(bindsym|bindcode|mode)\b", l):
            out.append((mode, l))
    return out


def without_removals(text):
    """The base's binding lines, each pair of BINDING_REMOVALS dropped once where it stands."""
    left, out = set(BINDING_REMOVALS), []
    for mode, l in binding_lines_in_modes(text):
        if (mode, l.strip()) in left:
            left.discard((mode, l.strip()))
            continue
        out.append(l)
    return out


def cmd_sway(root, base):
    cur = read(root, SWAY)
    old = git_show(root, base, SWAY)
    a, b = without_removals(old), binding_lines(cur)
    if a != b:
        for l in sorted(set(a) - set(b)):
            err(f"sway: binding gone or changed: {l.strip()}")
        for l in sorted(set(b) - set(a)):
            err(f"sway: binding added or changed: {l.strip()}")
        if set(a) == set(b):
            err("sway: the binding lines are the same but in another order")
    if "layer_effects" in cur:
        err("sway: layer_effects is still there")
    blur_disable = False
    for n, line in enumerate(cur.splitlines(), 1):
        s = line.split("#", 1)[0].strip() if not line.lstrip().startswith("bind") else line.strip()
        if not s:
            continue
        if re.match(r"blur\b", s):
            if s == "blur disable":
                blur_disable = True
            else:
                err(f"sway:{n}: {s} (only 'blur disable')")
        if re.search(r"\bblur\s+(enable|on|true|yes)\b", s) or re.search(r"\bblur_(?!disable)[a-z]+\b", s):
            err(f"sway:{n}: blur setting: {s}")
        for m in re.finditer(r"\bcorner_radius\s+([^\s;]+)", s):
            if m.group(1) != "0":
                err(f"sway:{n}: corner_radius {m.group(1)}")
    if not blur_disable:
        err("sway: no 'blur disable'")
    # swayfx divides by the shadow radius (the blur sigma): 0 is undefined, 1 is the smallest defined value
    radii = re.findall(r"^\s*shadow_blur_radius\s+(\S+)", cur, flags=re.M)
    if not radii:
        err("sway: no shadow_blur_radius")
    for r in radii:
        if not re.fullmatch(r"\d+", r) or int(r) < 1:
            err(f"sway: shadow_blur_radius {r} (swayfx divides by it: use 1 or more)")
    finish(f"sway: {len(b)} bindsym/bindcode/mode lines identical to {base}; blur disabled, corners square, "
           "no layer effects, shadow radius at least 1")


# ── 7. palette ──
def cmd_palette(root):
    base = os.path.join(root, SKEL)
    count = 0
    for d, _, files in os.walk(base):
        for f in files:
            p = os.path.join(d, f)
            count += 1
            with open(p, "rb") as fh:
                text = fh.read().decode("utf-8", "replace").lower()
            for v in OLD_PALETTE:
                if v in text:
                    err(f"{os.path.relpath(p, root)}: old palette value {v}")
    finish(f"no old palette value in the {count} files under etc/skel/.config")


def cmd_png_size(path, w, h):
    with open(path, "rb") as f:
        data = f.read(33)
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        err(f"{path}: not a PNG")
    else:
        pw, ph = struct.unpack(">II", data[16:24])
        if (pw, ph) != (w, h):
            err(f"{path}: {pw}x{ph}, expected {w}x{h}")
    finish(f"{os.path.basename(path)} is {w}x{h}")


# ── 11. colours copied from the tokens into the other programs' files ──
LOOK_END = "# ── input"
COPIES = {
    # file: (kind of colour syntax)
    "sway/config": "hash",
    "mako/config": "hash",
    "fuzzel/fuzzel.ini": "fuzzel",
    "swaylock/config": "bare",
    # the terminal's colours: a file the image owns, imported by the skel alacritty.toml (which writes no colour)
    "build_files/system_files/usr/share/ink/alacritty/colors.toml": "hash",
    "zellij/themes/ink.kdl": "hash",
}
TERM_COLOURS = "/usr/share/ink/alacritty/colors.toml"
TERM_SKEL = SKEL + "/alacritty/alacritty.toml"


def look_section(text):
    if LOOK_END not in text:
        err(f"sway: the marker '{LOOK_END}' that ends the look section is missing")
        return text
    return text[:text.index(LOOK_END)]


def strip_hash_comment(line, kind):
    """The line without its comment. In the hash-colour formats a comment starts with '#' followed by a space or at the
    start of the line ('#150F28' is a colour); zellij's comments start with //."""
    if line.lstrip().startswith("#") and not re.match(r"\s*#[0-9A-Fa-f]{3,8}\b", line):
        return ""
    line = re.sub(r"\s#\s.*$", "", line) if kind != "zellij" else line
    return re.sub(r"\s*//.*$", "", line)


def widget_alpha_byte(root):
    """$widget-alpha of _tokens.scss as the alpha byte a RRGGBBAA colour carries (0.70 -> B2)."""
    m = re.search(r"^\$widget-alpha:\s*([0-9.]+);", read(root, EWW + "/_tokens.scss"), flags=re.M)
    return f"{round(float(m.group(1)) * 255):02X}" if m else None


def colour_ok(hexval, where, allow_transparent=False, allow_alpha=None):
    """hexval: 6 or 8 hex digits. A token value, opaque (alpha FF when written), or with allow_alpha (the widgets'
    alpha byte) for a widget background."""
    tokens = {v[1:].upper() for v in TOKENS.values()}
    h = hexval.upper()
    if len(h) not in (6, 8):
        err(f"{where}: colour {hexval} is not RRGGBB or RRGGBBAA")
        return
    if h[:6] not in tokens:
        err(f"{where}: colour {hexval} is not a token value (eww/_tokens.scss)")
    if len(h) == 8 and h[6:] != "FF" and not (allow_transparent and h[6:] == "00") and h[6:] != (allow_alpha or "FF"):
        err(f"{where}: colour {hexval} is not opaque" + (f" (a widget background may carry {allow_alpha}, "
                                                         "$widget-alpha of _tokens.scss)" if allow_alpha else ""))


def strip_hash_comment_all(text):
    return "\n".join(re.sub(r"\s#\s.*$|^\s*#.*$", "", l) for l in text.splitlines())


def cmd_copied(root):
    count = 0
    for rel, kind in COPIES.items():
        path = rel if rel.startswith("build_files/") else f"{SKEL}/{rel}"
        text = read(root, path)
        if rel == "sway/config":
            text = look_section(text)
        section = ""
        for n, raw in enumerate(text.splitlines(), 1):
            where = f"{rel}:{n}"
            if kind == "fuzzel" or kind == "bare":
                line = "" if raw.lstrip().startswith("#") else raw
                m = re.match(r"\s*\[(.+)\]\s*$", line)
                if m:
                    section = m.group(1)
                    continue
                m = re.match(r"\s*([A-Za-z0-9_.-]+)\s*=\s*(\S+)", line)
                if not m:
                    continue
                key, value = m.groups()
                if (kind == "fuzzel" and section == "colors") or (kind == "bare" and key.endswith("color")):
                    if not re.fullmatch(r"[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", value):
                        err(f"{where}: {key}={value} is not RRGGBB or RRGGBBAA")
                    else:
                        # the screenshot menu's background is a widget background: the widgets' alpha, nothing else
                        widget_bg = kind == "fuzzel" and key == "background"
                        colour_ok(value, where, allow_alpha=widget_alpha_byte(root) if widget_bg else None)
                        count += 1
                elif re.search(r"#?\b[0-9A-Fa-f]{6}\b", value) and re.search(r"[0-9]", value):
                    err(f"{where}: a colour-like value outside the colour keys: {key}={value}")
                continue
            line = strip_hash_comment(raw, "zellij" if rel.startswith("zellij") else kind)
            for m in re.finditer(r"#([0-9A-Fa-f]+)\b", line):
                transparent_ok = rel == "sway/config" and re.match(r"\s*shadow_inactive_color\b", line) is not None
                colour_ok(m.group(1), where, allow_transparent=transparent_ok)
                count += 1
            if re.search(r"\b(rgba?|hsla?)\(", line):
                err(f"{where}: a colour function; write the token value")
    # the terminal: the skel file imports exactly the image's colours file and writes no colour of its own, and the
    # build installs that file (the Containerfile copies build_files into the build context, build.sh copies
    # system_files/. onto /)
    import tomllib
    skel = read(root, TERM_SKEL)
    try:
        conf = tomllib.loads(skel)
    except tomllib.TOMLDecodeError as e:
        err(f"alacritty/alacritty.toml: not valid TOML ({e})")
        conf = {}
    if conf.get("general", {}).get("import") != [TERM_COLOURS]:
        err(f"alacritty/alacritty.toml: [general] import is {conf.get('general', {}).get('import')}, expected ['{TERM_COLOURS}']")
    if "colors" in conf or re.search(r"#[0-9A-Fa-f]{6}", strip_hash_comment_all(skel)):
        err("alacritty/alacritty.toml: writes colours of its own (they belong to " + TERM_COLOURS + ")")
    shipped = "build_files/system_files" + TERM_COLOURS
    if not os.path.isfile(os.path.join(root, shipped)):
        err(f"{shipped} is missing")
    if not re.search(r"^COPY build_files /\s*$", read(root, "Containerfile"), flags=re.M):
        err("Containerfile: build_files is no longer copied into the build context")
    if not re.search(r"^cp -a /ctx/system_files/\. /\s*$", read(root, "build_files/build.sh"), flags=re.M):
        err("build.sh: system_files is no longer copied onto / (the terminal colours would not be installed)")
    finish(f"{count} colours copied into sway (look section), mako, fuzzel, swaylock, the terminal's colours file and zellij: all token "
           "values, all opaque (sway's transparent shadow_inactive_color excepted, and fuzzel's background at "
           f"$widget-alpha, {widget_alpha_byte(root)})")


# ── 12. known keys ──
# Exactly the keys in use, each checked against the program's man page (swaylock 1.8, mako 1.9, fuzzel 1.11, swayfx 0.6)
# when it was added. A new key fails here until it is verified against the man page and added on purpose.
KNOWN_KEYS = {
    "swaylock/config": {None: {
        "color", "inside-color", "ring-color", "key-hl-color", "bs-hl-color", "ring-ver-color", "inside-ver-color",
        "ring-wrong-color", "inside-wrong-color", "ring-clear-color", "inside-clear-color", "line-color", "text-color",
        "font", "indicator-radius", "show-failed-attempts"}},
    "mako/config": {
        None: {"font", "background-color", "text-color", "border-color", "progress-color", "border-size",
               "border-radius", "padding", "margin", "default-timeout", "layer", "max-history", "anchor"},
        "urgency=high": {"border-color", "default-timeout"},
        "mode=do-not-disturb": {"invisible"},
        "mode=ink-game": {"invisible"},
    },
    "fuzzel/fuzzel.ini": {
        "main": {"font", "prompt", "terminal", "width", "layer", "namespace"},
        "colors": {"background", "text", "match", "selection", "selection-text", "selection-match", "border"},
        "border": {"width", "radius"},
    },
}
SWAY_LOOK_KEYS = {
    "set", "font", "default_border", "workspace_layout", "default_orientation", "title_align", "titlebar_padding",
    "titlebar_border_thickness", "gaps", "corner_radius", "blur", "shadows", "shadow_blur_radius", "shadow_offset",
    "shadow_color", "shadow_inactive_color", "default_dim_inactive", "client.focused", "client.focused_inactive",
    "client.unfocused", "client.urgent", "output",
}
VERIFY = "verify it against the program's man page, then add it to KNOWN_KEYS in check-look.py on purpose"


def cmd_keys(root):
    count = 0
    for rel, sections in KNOWN_KEYS.items():
        section = None
        for n, raw in enumerate(read(root, f"{SKEL}/{rel}").splitlines(), 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            m = re.fullmatch(r"\[(.+)\]", line)
            if m:
                section = m.group(1)
                if section not in sections:
                    err(f"{rel}:{n}: section [{section}] is not known: {VERIFY}")
                continue
            key = re.split(r"\s*=", line, maxsplit=1)[0].strip()
            count += 1
            if key not in sections.get(section, set()):
                err(f"{rel}:{n}: key '{key}'{f' in [{section}]' if section else ''} is not known: {VERIFY}")
    for n, raw in enumerate(look_section(read(root, SWAY)).splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        count += 1
        key = line.split()[0]
        if key not in SWAY_LOOK_KEYS:
            err(f"sway/config:{n}: option '{key}' in the look section is not known: {VERIFY}")
    finish(f"{count} keys of swaylock, mako, fuzzel and the sway look section are all known")


# ── 13. commands of eww.yuck ──
def yuck_commands(src):
    out = set()
    for f in [w for top in parse(src) if is_form(top) for w in walk(top)]:
        items = f[1]
        for i, x in enumerate(items[:-1]):
            if not is_form(x) and x[0] == "sym" and re.fullmatch(r":on[a-z]+", x[1]):
                v = items[i + 1]
                if is_form(v):
                    out.add(("form", x[1]))
                else:
                    out.add(v[1] if v[0] != "expr" else "{" + v[1] + "}")
    return out


# commands changed on purpose: the base's command -> the command that replaces it (a base that already has the new
# command is not affected). The default-device button passes the device's numeric id, never its name (step 15).
COMMAND_CHANGES = {
    "~/.config/eww/scripts/audio default ${kind} '${d.name}'": "~/.config/eww/scripts/audio default ${kind} ${d.id}",
    # feature 0009 R-41 (plan 0009 T-3): the patched widget program hands a widget's values to the shell as "$1", "$2"
    # and replaces no placeholder; these are the nine commands that used one (as written in eww.yuck, escapes included)
    # feature 0009 R-45 (plan 0009 T-8): the scroll's direction ("up" or "down") goes to the audio script, which hands
    # wpctl a step of 5%+ or 5%- (eww's "up" and "down" made 5%up and 5%down, which wpctl refused)
    "wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 5%{}": '~/.config/eww/scripts/audio scroll \\"$1\\"',
    "~/.config/eww/scripts/audio set ${kind} {}": '~/.config/eww/scripts/audio set ${kind} \\"$1\\"',
    "brightnessctl -q set {}%": 'brightnessctl -q set \\"$1%\\"',
    "~/.config/eww/scripts/apps search '{}'": '~/.config/eww/scripts/apps search \\"$1\\"',
    # plan 0009 T-6: Enter's command detached, see TEXT_COMMAND
    "~/.config/eww/scripts/apps run '{}'": 'setsid -f ~/.config/eww/scripts/apps run \\"$1\\"',
    # feature 0009 R-54 (plan 0009 T-21): the pointer position is kept by the layout script, in the runtime folder only
    "echo '{0} {1}' > $XDG_RUNTIME_DIR/ink-ptr": '~/.config/eww/scripts/wslayout ptr-at \\"$1\\" \\"$2\\"',
}


def cmd_commands(root, base):
    try:
        new = yuck_commands(read(root, EWW + "/eww.yuck"))
        old = {COMMAND_CHANGES.get(c, c) for c in yuck_commands(git_show(root, base, EWW + "/eww.yuck"))}
    except YuckError as e:
        err(f"eww.yuck: {e}")
        finish("")
    for c in sorted(new - old):
        err(f"eww.yuck: a command that {base} does not have: {c}")
    for c in sorted(old - new):
        err(f"eww.yuck: a command of {base} that is gone: {c}")
    finish(f"the {len(new)} distinct commands of the :on... attributes are the same as {base}'s")


# ── 14. variables and expressions of eww.yuck ──
EWW_BUILTIN_VARS = {"EWW_TIME", "EWW_CPU", "EWW_RAM", "EWW_DISK", "EWW_BATTERY", "EWW_NET", "EWW_TEMPS",
                    "EWW_CONFIG_DIR", "EWW_CMD", "EWW_EXECUTABLE"}
EWW_FUNCTIONS = {"round", "floor", "ceil", "min", "max", "powi", "powf", "log", "sin", "cos", "tan", "cot", "degtorad",
                 "radtodeg", "matches", "replace", "search", "captures", "strlength", "substring", "arraylength",
                 "objectlength", "jq", "get_env", "formattime", "formatbytes"}
LITERAL_SYMS = {"true", "false", "null"}
OPS = ["?:", "?.", "==", "!=", "<=", ">=", "&&", "||", "=~", "+", "-", "*", "/", "%", "<", ">", "?", ":", "!"]


class ExprError(Exception):
    pass


def expr_tokens(text):
    """Tokens of a simplexpr: ('str', inner-exprs), ('num',), ('id', name, called), ('op', op), punctuation."""
    out = []
    i = 0
    while i < len(text):
        c = text[i]
        if c.isspace():
            i += 1
        elif c in "\"'`":
            j = i + 1
            inner = []
            while j < len(text) and text[j] != c:
                if text[j] == "\\":
                    j += 2
                    continue
                if text.startswith("${", j):
                    k = scan_expr(text, j + 1)
                    inner.append(text[j + 2:k])
                    j = k + 1
                    continue
                j += 1
            if j >= len(text):
                raise ExprError("unterminated string")
            out.append(("str", inner))
            i = j + 1
        elif c.isdigit():
            m = re.match(r"\d+(\.\d+)?", text[i:])
            out.append(("num",))
            i += len(m.group(0))
        elif c.isalpha() or c == "_":
            m = re.match(r"[A-Za-z_][A-Za-z0-9_]*((\??\.)[A-Za-z_][A-Za-z0-9_-]*)*", text[i:])
            name = m.group(0)
            i += len(name)
            rest = text[i:].lstrip()
            out.append(("id", re.split(r"\??\.", name)[0], rest.startswith("(") and "." not in name))
        elif re.match(r"\??\.[A-Za-z_]", text[i:]):
            # a field after an index or a call: x["/"].used_perc
            m = re.match(r"\??\.[A-Za-z_][A-Za-z0-9_-]*", text[i:])
            out.append(("field",))
            i += len(m.group(0))
        elif c in "()[],":
            out.append((c,))
            i += 1
        else:
            for op in OPS:
                if text.startswith(op, i):
                    out.append(("op", op))
                    i += len(op)
                    break
            else:
                raise ExprError(f"unexpected character {c!r}")
    return out


def check_expr(text, names, where):
    """Best-effort grammar and name check of one simplexpr; `names` are the variables in scope."""
    try:
        toks = expr_tokens(text)
    except (ExprError, YuckError) as e:
        err(f"{where}: {e} in {{{text}}}")
        return
    if not toks:
        err(f"{where}: empty expression")
        return
    expect = True            # an operand is expected
    stack = []               # '(' group, 'call', '[' array or index
    ternary = 0
    prev = None
    for t in toks:
        k = t[0]
        if k == "field":
            if expect:
                err(f"{where}: a field where an operand is expected in {{{text}}}")
                return
            prev = t
            continue
        if k in ("str", "num", "id"):
            if not expect:
                err(f"{where}: two operands in a row in {{{text}}}")
                return
            expect = False
            if k == "str":
                for inner in t[1]:
                    check_expr(inner, names, where)
            elif k == "id":
                name, called = t[1], t[2]
                if called:
                    if name not in EWW_FUNCTIONS:
                        err(f"{where}: unknown function {name}() in {{{text}}}")
                elif name not in LITERAL_SYMS and name not in names:
                    err(f"{where}: variable '{name}' is not defined here (in {{{text}}})")
        elif k == "op":
            op = t[1]
            if op == "?.":
                err(f"{where}: '?.' after a non-name in {{{text}}}")
                return
            if expect:
                if op not in ("!", "-"):
                    err(f"{where}: operator '{op}' where an operand is expected in {{{text}}}")
                    return
                continue
            if op == "!":
                err(f"{where}: '!' after an operand in {{{text}}}")
                return
            if op == "?":
                ternary += 1
            elif op == ":":
                ternary -= 1
                if ternary < 0:
                    err(f"{where}: ':' without '?' in {{{text}}}")
                    return
            expect = True
        elif k in ("(", "["):
            if expect:
                stack.append(k)
            elif k == "(" and prev and prev[0] == "id" and prev[2]:
                stack.append("call")
                expect = True
                prev = t
                continue
            elif k == "[":
                stack.append("index")
                expect = True
                prev = t
                continue
            else:
                err(f"{where}: '{k}' after an operand in {{{text}}}")
                return
            expect = True
        elif k in (")", "]"):
            if not stack:
                err(f"{where}: '{k}' without an opening in {{{text}}}")
                return
            top = stack.pop()
            want = ")" if top in ("(", "call") else "]"
            if k != want:
                err(f"{where}: '{k}' closes a '{top}' in {{{text}}}")
                return
            empty_ok = top in ("call", "[") and prev[0] in ("(", "[")
            if expect and not empty_ok:
                err(f"{where}: an operand is missing before '{k}' in {{{text}}}")
                return
            expect = False
        elif k == ",":
            if not stack or stack[-1] not in ("call", "[") or expect:
                err(f"{where}: misplaced ',' in {{{text}}}")
                return
            expect = True
        prev = t
    if stack:
        err(f"{where}: '{stack[-1]}' never closed in {{{text}}}")
    elif expect:
        err(f"{where}: the expression ends on an operator in {{{text}}}")
    elif ternary:
        err(f"{where}: '?' without ':' in {{{text}}}")


def check_value(tok, names, where):
    if is_form(tok):
        return
    kind, text = tok[0], tok[1]
    if kind == "expr":
        check_expr(text, names, where)
    elif kind == "str":
        i = 0
        while True:
            i = text.find("${", i)
            if i < 0:
                break
            k = scan_expr(text, i + 1)
            check_expr(text[i + 2:k], names, where)
            i = k + 1
    elif kind == "sym" and not text.startswith(":") and not re.fullmatch(r"-?\d+(\.\d+)?", text) \
            and text not in LITERAL_SYMS and text not in names:
        err(f"{where}: variable '{text}' is not defined here")


def check_form(form, names, src):
    where = f"eww.yuck:{line_of(src, form[2])}"
    items = form[1]
    if head(form) == "for":
        # (for VAR in ITERABLE BODY...)
        if len(items) < 5 or items[1][0] != "sym" or items[2][1] != "in":
            err(f"{where}: a for that is not (for VAR in ITERABLE ...)")
            return
        check_value(items[3], names, where)
        inner = names | {items[1][1]}
        for x in items[4:]:
            check_form(x, inner, src) if is_form(x) else check_value(x, inner, where)
        return
    for x in items[1:]:
        if is_form(x):
            check_form(x, names, src)
        else:
            check_value(x, names, where)


def cmd_variables(root):
    src = read(root, EWW + "/eww.yuck")
    try:
        forms = parse(src)
    except YuckError as e:
        err(f"eww.yuck: {e}")
        finish("")
    globals_ = set(EWW_BUILTIN_VARS)
    for f in forms:
        if is_form(f) and head(f) in ("defvar", "defpoll", "deflisten"):
            globals_.add(f[1][1][1])
    exprs = 0
    for f in forms:
        if not is_form(f):
            continue
        h = head(f)
        if h in ("defvar", "defpoll", "deflisten"):
            for x in f[1][2:]:
                check_value(x, globals_, f"eww.yuck:{line_of(src, f[2])}")
        elif h in ("defwidget", "defwindow"):
            params = {p.lstrip("?") for p in (t[1] for t in f[1][2][1])} if is_form(f[1][2]) else set()
            for x in f[1][3:]:
                if is_form(x):
                    check_form(x, globals_ | params, src)
                else:
                    check_value(x, globals_ | params, f"eww.yuck:{line_of(src, f[2])}")
        exprs += sum(1 for w in walk(f) for t in w[1] if not is_form(t) and t[0] == "expr")
    finish(f"every name read by the {exprs} {{...}} expressions and the ${{...}} interpolations of eww.yuck is defined "
           "(globals, parameters, for variables, EWW_*); every expression has a plausible shape")


# ── 19. the polls that stop in a game (feature 0017 R-27, R-29) ──
GAME_PAUSED = ("nt", "qs")   # the notification list and the quick settings
GAME_SAFETY = "priv"         # microphone, camera and screen sharing: never stopped by any condition


def cmd_game_pause(root):
    try:
        forms = [f for f in parse(read(root, EWW + "/eww.yuck")) if is_form(f)]
    except YuckError as e:
        err(f"eww.yuck: {e}")
        finish("")
    game = [f for f in forms if head(f) == "defvar" and f[1][1][1] == "game"]
    if len(game) != 1 or len(game[0][1]) != 3 or is_form(game[0][1][2]) or game[0][1][2][:2] != ("sym", "false"):
        err("eww.yuck: the game mode needs one (defvar game false)")
    polls = {f[1][1][1]: (head(f), kwargs(f).get("run-while")) for f in forms if head(f) in ("defpoll", "deflisten")}
    for name in (*GAME_PAUSED, GAME_SAFETY):
        if polls.get(name, ("",))[0] != "defpoll":
            err(f"eww.yuck: no defpoll '{name}'")
    for name, (_, cond) in polls.items():
        if name == GAME_SAFETY:
            if cond is not None:
                err(f"eww.yuck: the privacy indicator {name} must have no :run-while (feature 0017 R-29)")
        elif name in GAME_PAUSED:
            if cond is None or is_form(cond) or cond[0] != "expr" or cond[1].strip() != "!game":
                err(f"eww.yuck: the poll '{name}' must have :run-while {{!game}} (feature 0017 R-27)")
        elif cond is not None and re.search(r"\bgame\b", cond[1]):
            err(f"eww.yuck: the poll '{name}' must not stop in a game")
    finish(f"in a game the polls {', '.join(GAME_PAUSED)} stop, {GAME_SAFETY} and every other one go on")


# ── 1. no widget command and no launcher script hands a value to a shell (feature 0009: R-28 to R-31, R-36, R-38) ──
# eww runs every :on... attribute with /bin/sh -c, and the patched widget program (build-eww.sh) hands a widget's own
# value (the text typed into an input, a slider's number) to that shell as "$1", "$2". What else reaches the command
# string is pasted into it: a ${...} interpolation of a variable, a widget parameter or a for variable. So:
#   R-28   no command holds a brace: the placeholder ({}, {0}) in any form, or a piece of one
#   R-29   a command reads only fields declared safe below (integer identifiers, numbers, booleans, the token of R-7) or
#          fixed text written in eww.yuck; a value is followed through widget parameters, window parameters and for
#          variables to the variable and the path it is read from; a declaration holds only for the definition it names
#   R-30   the only other reads are the workspace and output names of finding 0008, each command listed exactly
#   R-31   the launcher's scripts start a shell only with a fixed script that takes the value as "$1", and hand the
#          window manager no value built at run time
#   R-55   the launcher's Python script does not start itself by its own path
#   R-38   the launcher's scripts and widgets start no input program of their own (fuzzel, wofi, rofi...)
#   [value-text]  (no requirement states it; the refusing choice of plan 0009 T-4) a command that receives text from the
#          widget program (an input's :onchange and :onaccept, an eventbox's :ondropped, a combo box's :onchange) is
#          one call of a script of ~/.config/eww/scripts/ whose words are plain words or exactly "$1"
#   [positional]  (no requirement states it either) a positional parameter ($1, "$@") is read only inside double
#          quotes and never inside a command substitution
#   [lexical]  a ';' glued to a word, or a quote that the check does not read as a string, may be read otherwise by
#          eww: refused
# R-36: the earlier rule for audio devices is this rule: a device's name or description is no declared field, and its
# self-test cases are judged by this rule (SHELL_SELF_TESTS, "device:").
# A self-test (SHELL_SELF_TESTS) is judged before any file of the repository is read; the check fails when it fails.
# Limits: a variable is trusted for exactly the paths declared here, on the word of the script that fills it (written
# next to each declaration); and the scripts called by a command are trusted to handle "$1" as data (the launcher's own
# scripts are read by R-31; the others are not read).
SCRIPTS_DIR = EWW + "/scripts"
SCRIPTS_HOME = "~/.config/eww/scripts/"
# every :on... attribute (any spelling: :on-click and :onClick are judged too, though eww knows only :onclick); :on
# alone is a parameter of the quick settings' tile, not a command
COMMAND_ATTR = re.compile(r":on[-_]?[a-z][a-z0-9_-]*", re.I)
IDX = "[]"           # a path step that indexes by a number or a computed value
MAX_PATH = 16        # steps; a longer path (a widget that calls itself) is refused
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")

# variable -> ((kind of its definition, its command or initial value, as written), {path: what the field holds})
SAFE_FIELDS = {
    # scripts/audio devices: the server's numeric index of each device
    "adev": (("defpoll", "~/.config/eww/scripts/audio devices"), {".sinks[].id": "integer", ".sources[].id": "integer"}),
    # ink-scratch watch: the window manager's container id of each minimised window
    "scratch": (("deflisten", "ink-scratch watch"), {"[].id": "integer"}),
    # scripts/apps pushes these three (eww update): q is the token of feature 0009 R-7, builtin a boolean
    "dock_apps": (("defvar", "[]"), {"[].q": "token", "[].builtin": "boolean"}),
    "results": (("defvar", "[]"), {"[].q": "token"}),
    "pinned": (("defvar", "[]"), {"[].q": "token"}),
    # scripts/expose pushes it (eww update): a window's container id, and whether a workspace is the scratchpad's
    "expose": (("defvar", "[]"), {"[].workspaces[].windows[].id": "integer", "[].workspaces[].scratch": "boolean"}),
}
# (window, parameter) -> what it holds: scripts/screens opens the bar with --arg mon=<the monitor's index>
SAFE_WINDOW_PARAMS = {("bar", "mon"): "integer"}
SAFE_KINDS = {"integer", "number", "boolean", "token"}
# never declared safe (feature 0009 R-29): the search text, the confirmation message, and names of any kind
NEVER_SAFE_VARIABLES = {"query", "lmsg"}
NEVER_SAFE_FIELDS = {"name", "desc", "description", "title", "initial", "icon", "comment", "keywords", "generic",
                     "output", "ssid", "artist", "summary", "body", "app", "thumb", "label"}

# R-30: the commands that pass a workspace or an output name (finding 0008), exactly, until that finding's fix removes
# them: (finding, scope, attribute, the command as written, the reads it may make)
EXCEPTIONS = [
    ("0008", ("defwidget", "bar-content"), ":onclick", "swaymsg workspace ${ws.name}", {"workspaces[].name"}),
    ("0008", ("defwidget", "wsdock"), ":onclick", "swaymsg workspace ${ws.name}", {"workspaces[].name"}),
    ("0008", ("defwidget", "expose-ws"), ":onclick",
     '{scratch ? "" : "~/.config/eww/scripts/expose header ${name}"}', {"expose[].workspaces[].name"}),
    ("0008", ("defwidget", "expose-view"), ":onclick", "~/.config/eww/scripts/expose newws ${scr.output}",
     {"expose[].output"}),
]
FINDING_0008_READS = {"workspaces[].name", "expose[].workspaces[].name", "expose[].output"}
# an exception holds only while the variable it reads keeps this definition
EXCEPTION_SOURCES = {"workspaces": ("deflisten", "~/.config/eww/scripts/workspaces"), "expose": ("defvar", "[]")}

# Listed on 2026-11-23 by plan 0009 T-4: the commands that still use the placeholder, which plan 0009 T-3 converts to
# "$1" (feature 0009 R-41). With --strict (the acceptance mode) they fail like any other; without it their placeholder
# and value-text reasons are printed as PENDING and do not fail, every other reason still does. An entry that no longer
# matches a command fails in both modes: the list can only shrink, to nothing. Emptied by plan 0009 T-3 on 2026-11-24:
# every command reads its values as "$1", "$2" (COMMAND_CHANGES lists the nine).
PENDING_T3 = []
PENDING_TAGS = ("[R-28]", "[value-text]")

# the widget program passes text to these commands; they may only call a script, with plain words and "$1"
TEXT_ATTRS = {("input", ":onchange"), ("input", ":onaccept"), ("combo-box-text", ":onchange"),
              ("eventbox", ":ondropped")}
PLAIN_WORD = "(?:[A-Za-z0-9_./:%+=,@-]|\x01)+"
# `setsid -f` may come first (and nothing else): it runs the script in a session of its own, with its arguments as
# given, so that eww's command timeout does not cut it (an input's :onaccept gets eww 0.6's 200 ms whatever :timeout says)
TEXT_COMMAND = re.compile(r"[ \t]*(?:setsid[ \t]+-f[ \t]+)?~/\.config/eww/scripts/([A-Za-z0-9_][A-Za-z0-9_.-]*)((?:[ \t]+(?:" + PLAIN_WORD +
                          r'|"\$[1-9]"))*)[ \t]*')
POSITIONAL = re.compile(r"\$(?:[0-9@*]|\{[#!]?[0-9@*])")
# feature 0009 R-42: every command attribute of an input is exactly one of these, written as in eww.yuck (escapes
# resolved): the input's text goes only to the launcher's script, as the one word "$1" after `search` or `run`
INPUT_COMMAND = re.compile(r'(?:setsid -f )?~/\.config/eww/scripts/apps (?:search|run) "\$1"')
# feature 0009 R-43: what the rules of this check do not read, printed with its result
STATED_LIMIT = ("stated limit (feature 0009 R-43): this check reads eww.yuck and the launcher's scripts "
                f"({', '.join(('apps', 'dash', 'launch'))}); it does not read the session's other scripts, which "
                "receive no text of an input and no token, nor the programs that produce the fields declared safe "
                "(SAFE_FIELDS), whose word for what they put there is taken; nor what a file that the launcher's script "
                "writes is used for afterwards, a desktop entry that it would write and then start included; nor the "
                "programs of the launcher's allow list (PY_PROGRAMS), whose being compiled in the image is taken from "
                "where each is built or packaged; in the launcher's Python script it takes that no public attribute of a "
                "value other than a module leads to a module, and takes the text a program is given after `--` "
                "(PY_PROGRAM_FORMS) as shown or used as text by that program")
# feature 0009 R-55: the spellings of the script's own file that the check cannot see, printed with its result. None of
# them can stand where the program of a start stands (R-31 lets only a name of PY_PROGRAMS, written there, stand there)
OWN_PATH_LIMIT = ("stated limit (feature 0009 R-55): in the arguments of a start, the check sees the launcher's script's "
                  "own file as a string written there whose last part is its file name, as __file__, as sys.argv whole, "
                  "cut from its start or with a step, or read at anything but a positive number written there, and as a "
                  "name that an assignment gives one of these; it does not see a path that is computed otherwise "
                  "(read from a file, joined from pieces of its name, ending in `/.` or a line feed) or held otherwise "
                  "(an attribute, a function's parameter, its default or what it returns, the variable of a loop or of "
                  "a `with`), which can stand only where a program of the allow list takes text, nor a file of another "
                  "name that leads to the script (a link, a copy, a program of the allow list replaced on the search "
                  "path, a desktop entry)")
# feature 0009 R-56: how the scripts are read, and which are not, printed with its result
BYTES_LIMIT = ("stated limit (feature 0009 R-56): the scripts are read as bytes and taken as UTF-8, and one that holds a "
               "coding line, a carriage return, a null, a byte order mark or a byte that is not UTF-8 is refused; read are "
               f"every file of {', '.join(d.removeprefix('build_files/system_files/') for d in (SCRIPTS_DIR, 'build_files/system_files/usr/bin'))}, "
               "and elsewhere in the session's files those that begin with #!, are named as a script or may be executed; a "
               "command written in a configuration file (sway/config, eww.yuck), a script made at run time or one that the "
               "image's build writes (/usr/bin/eww, written by build_files/build-eww.sh) is not one of them; a link to a file is followed on the "
               "machine that runs the check, not in the image, and one that leads nowhere is refused only in those two "
               "folders or when it is named as a script")
# feature 0009 R-58, R-59 and the shell rule of R-31: what they do not see, printed with the check's result
FIRST_LINE_LIMIT = ("stated limit (feature 0009 R-58): the first line of a script is compared, not what it leads to: the "
                    "python3 that /usr/bin/env finds on the search path, and a program that starts a script by naming "
                    "another interpreter, are not judged")
LOCALE_LIMIT = ("stated limit (feature 0009 R-59): the check sees the name of a locale variable only where it is written "
                "whole, quotes and backslashes apart; it does not see a name made at run time or of pieces (through a "
                "variable, an expansion or an escape such as \\x5f), nor a locale set outside the scripts it reads: by a file "
                "that a script sources, by a configuration file (sway/config, eww.yuck, environment.d) or by the system; and it "
                "takes an accepted text such as LC_ALL=C for an assignment of that value wherever it stands (inside an "
                "expansion, an array, a string or a dictionary that is not an environment), also after `export` or `env` "
                "was redefined and when its name is used again, where another locale can be set")
SHELL_LIMIT = ("stated limit (feature 0009 R-31): the reading of shell text is partial: in launch and dash, a $ just before a "
               "quote ($'...', $\"...\"), here-documents and aliases are refused because they are not read; quotes inside "
               "${...} and nested backquotes are not followed, so what stands in them or after them can be misread; "
               "`source`, `.` and `trap` are seen only as the first word of a command; a command whose name is held by a "
               "variable or made by a brace expansion ({eval,...}) is not seen as the command that it runs")
# feature 0009 R-57: what the rule on the starts of the widgets takes for granted, printed with its result
STARTS_LIMIT = ("stated limit (feature 0009 R-57): the check sees that a widget starts a program detached, or one that it "
                "takes for ending at once (WIDGET_SHORT and the session's scripts); of those scripts it reads only "
                "launch, from the line that refuses to start without a runtime folder to its end")
# expression functions whose result is made of their arguments (so the arguments are followed); any other is refused
PURE_FUNCTIONS = EWW_FUNCTIONS - {"get_env"}

# the launcher: its scripts (R-31) and its widgets (R-38)
LAUNCHER_SCRIPTS = ("apps", "dash", "launch")
LAUNCHER_WIDGETS = {"launcher", "launcher-long", "app-tile", "result-row", "dock-item", "dock-app"}
INPUT_PROGRAMS = {"fuzzel", "wofi", "rofi", "rofi-wayland", "dmenu", "dmenu_run", "bemenu", "bemenu-run", "tofi",
                  "tofi-run", "tofi-drun", "wmenu", "wmenu-run", "fzf", "sk", "gum", "zenity", "qarma", "yad", "kdialog",
                  "walker", "anyrun", "ulauncher", "kickoff", "whiptail", "dialog", "xdialog", "gdialog", "sirula",
                  "wldash", "nwg-menu", "nwggrid", "nwg-drawer", "lavalauncher", "jgmenu"}
SHELLS = {"sh", "bash", "dash", "zsh", "ksh", "mksh", "ash", "yash", "posh", "fish", "csh", "tcsh", "busybox", "rbash",
          "oksh", "loksh", "pdksh", "nu", "elvish", "xonsh"}
WM_COMMANDS = {"swaymsg", "i3-msg"}
# The allow list of the programs the launcher's Python script may start (feature 0009 R-31, Q-19: starting a script
# that a shell interprets starts a shell, so the script starts no shell and no script of the session, by any path). Each
# is a compiled program started by its bare name, and each is checked below; adding one means checking that it is
# compiled in the image and never runs an argument as code. The script does not start itself either (R-55): its own file
# is one it can write, so a start of it would run whatever was written there, which this check never read.
PY_PROGRAMS = {
    "eww-wayland": "the widget program, compiled by the image (build_files/build-eww.sh); only the commands of "
                   "EWW_SUBCOMMANDS, none of which runs an argument, with the arguments of PY_PROGRAM_FORMS",
    "swaymsg": "the window manager's compiled client; only the arguments of PY_PROGRAM_FORMS, all written in the "
               "script, since the window manager runs a command it is given",
    "notify-send": "the compiled client of the notification service, which shows its arguments as text",
    "gtk-launch": "GTK 3's compiled launcher, which starts a desktop entry by its identifier through GLib",
    "gtk4-launch": "GTK 4's compiled launcher, which starts a desktop entry by its identifier through GLib",
}
# programs that are scripts a shell interprets although their names do not say so, with where that is decided
PY_SHELL_SCRIPTS = {
    "eww": "the image's /usr/bin/eww is a shell script in front of eww-wayland (build_files/build-eww.sh)",
}
# The commands of the widget program's client the launcher's script may ask (finding M-2 of plan 0009's re-check T-12):
# each was run on the image's build with no daemon running, and none started one (only `open` and `open-many` do, and
# `daemon`; `poll` is no command of that build); none runs an argument. `open` would start a daemon when none answers,
# and that daemon runs the session's scripts through `sh -c`.
EWW_SUBCOMMANDS = {"update", "get", "active-windows", "close"}
# The arguments each program may be given, by position (finding F-1 of plan 0009's re-check T-16: an option placed after
# eww's command, the window manager's `exec` with literal arguments). A form is (the slots of the arguments that follow
# the program, in order; the slot of every further argument, or None when there is none; how many further arguments the
# list must write at least). A slot is ("is", {values}): a value written in the script (see written_values) each of
# whose possible values is one of these; ("set", {names}): `NAME=...`, a string or an f-string whose text begins with
# NAME and `=`, NAME one of these, so that it is never an option; ("text",): any value, which the program takes as text
# and never as an option (it comes after `--`, or is the text that command takes). The variables and windows are those
# of eww.yuck the launcher reads and writes; the modes are the launcher's two and the default one.
EWW_UPDATE_VARIABLES = {"query", "results", "sel", "qgen", "pinned", "lmsg", "dock_apps"}
EWW_GET_VARIABLES = {"qgen", "query", "results", "pinned", "sel", "lmsg"}
EWW_CLOSE_WINDOWS = {"dashboard", "launcher", "expose"}
SWAY_MODES = {"default", "launcher", "launcher-pinned"}
PY_PROGRAM_FORMS = {
    "eww-wayland": [((("is", {"update"}),), ("set", EWW_UPDATE_VARIABLES), 1),
                    ((("is", {"get"}), ("is", EWW_GET_VARIABLES)), None, 0),
                    ((("is", {"active-windows"}),), None, 0),
                    ((("is", {"close"}),), ("is", EWW_CLOSE_WINDOWS), 1)],
    "swaymsg": [((("is", {"-q"}), ("is", {"mode"}), ("is", SWAY_MODES)), None, 0)],
    "notify-send": [((("is", {"--app-name=Launcher"}), ("is", {"--"}), ("text",)), ("text",), 0)],
    "gtk-launch": [((("is", {"--"}), ("text",)), None, 0)],
    "gtk4-launch": [((("is", {"--"}), ("text",)), None, 0)],
}
# The first line of a Python script of the launcher, exactly. The rules below judge the modules it imports by their names,
# which holds only in isolated mode (-I): without it Python looks for them first in the script's own folder, and in the
# folders of PYTHONPATH and of the user's site-packages, where a file of the same name would run at the import.
PY_FIRST_LINE = "#!/usr/bin/python3 -I"
# the calls that start a program: subprocess's run and Popen, called by these names (every other name of subprocess
# that starts one is outside PY_MODULE_NAMES)
PY_SPAWN = {"run", "Popen"}
# The kinds of syntax the launcher's Python script may hold at all (finding F-1: an allow list of forms, not a list of
# bad ones). Left out on purpose, so refused wherever they appear: `global` and `nonlocal`, `del`, the walrus `:=`, a
# starred value (`*x` in a call, a list or an assignment), an annotated assignment, `match` and its patterns (a capture
# binds a name, a class pattern reads an attribute without an attribute node), `async` and `await`, `except*`, type
# parameters and aliases, template strings, and anything a later Python adds.
PY_NODES = {"Module", "Expr", "Assign", "AugAssign", "If", "For", "While", "Break", "Continue", "Pass", "Return",
            "Raise", "Try", "ExceptHandler", "With", "withitem", "FunctionDef", "Lambda", "arguments", "arg", "ClassDef",
            "Import", "alias", "Yield", "YieldFrom", "Call", "keyword", "Attribute", "Subscript", "Slice", "Name", "Load",
            "Store", "Constant", "JoinedStr", "FormattedValue", "List", "Tuple", "Dict", "Set", "ListComp", "SetComp",
            "DictComp", "GeneratorExp", "comprehension", "IfExp", "BoolOp", "And", "Or", "BinOp", "Add", "Sub", "Mult",
            "Div", "FloorDiv", "Mod", "Pow", "LShift", "RShift", "BitAnd", "BitOr", "BitXor", "UnaryOp", "Not", "USub",
            "UAdd", "Invert", "Compare", "Eq", "NotEq", "Lt", "LtE", "Gt", "GtE", "In", "NotIn", "Is", "IsNot"}
# The keywords a spawn call may be given (finding M-2): an allow list. Any other keyword (executable, shell, env, cwd,
# preexec_fn, pass_fds, user, process_group, ...) can make something else than the program run, or run it otherwise; a
# spawn call takes its argument list as its one positional argument, since a second position is Popen's bufsize, the
# third its executable, the ninth its shell.
PY_SPAWN_KEYWORDS = {"stdin", "stdout", "stderr", "timeout", "check", "capture_output", "start_new_session"}
# The modules the launcher's script may import, each by `import NAME` alone (finding M-2: an allow list, not a ban list),
# and the only names it may reach through them: a module object is reached by its own import name only, and only as the
# root of one of these dotted names, written out whole. None of them is a module, and none starts a program but the
# spawn calls of subprocess, which the rules below follow (both are verified on the running Python, see
# py_declaration_problems). ctypes is imported only in PY_FFI_FUNCTION and judged by the FFI rules.
PY_MODULE_NAMES = {
    "configparser": {"RawConfigParser"},
    "ctypes": {"CDLL", "c_void_p", "c_char_p"},
    "fcntl": {"flock", "LOCK_EX", "LOCK_NB"},
    "glob": {"glob", "escape"},
    "json": {"dump", "dumps", "load", "loads"},
    "os": {"O_CLOEXEC", "O_CREAT", "O_DIRECTORY", "O_EXCL", "O_NOFOLLOW", "O_NONBLOCK", "O_RDONLY", "O_RDWR",
           "O_WRONLY", "close", "environ.get", "fchmod", "fdopen", "fsdecode", "fstat", "fsync", "ftruncate", "getuid",
           "lstat", "makedirs", "mkdir", "open", "pread", "pwrite", "replace", "rmdir", "scandir", "sep",
           "stat", "unlink", "urandom", "path.basename", "path.dirname", "path.expanduser",
           "path.getmtime", "path.getsize", "path.isabs", "path.isdir", "path.join", "path.realpath", "path.splitext"},
    "re": {"ASCII", "compile", "fullmatch"},
    "stat": {"S_IMODE", "S_ISLNK", "S_ISREG"},
    "subprocess": {"run", "Popen", "DEVNULL", "TimeoutExpired", "SubprocessError"},
    "sys": {"argv", "exit", "stderr.write", "stdout.isatty"},
    "tempfile": {"mkstemp"},
    "time": {"monotonic", "sleep", "time"},
    "unicodedata": {"category"},
}
# The built-in names the script may use (finding M-2): any other built-in name, even as a name of its own, is refused
# (help() starts a pager through a shell, breakpoint() a debugger, getattr() and its kin reach any attribute by a name
# built at run time, type() and object() build classes, globals() and vars() hold the modules).
PY_BUILTINS = {"AttributeError", "BaseException", "BlockingIOError", "Exception", "FileExistsError",
               "FileNotFoundError", "OSError", "TypeError", "UnicodeDecodeError", "UnicodeEncodeError", "UnicodeError",
               "ValueError", "all", "any", "bool", "bytearray", "chr", "dict", "enumerate", "frozenset", "int",
               "isinstance", "len", "list", "max", "next", "open", "ord", "print", "range", "reversed", "set", "sorted",
               "str"}
# (not __file__: since R-55 the script has no use for its own path)
PY_DUNDER_NAMES = {"__name__", "__doc__"}
# built-ins that reach any attribute, namespace or class by a value built at run time: never in PY_BUILTINS (verified by
# py_declaration_problems)
PY_REACHING_BUILTINS = {"getattr", "setattr", "delattr", "vars", "globals", "locals", "dir", "type", "object", "super",
                        "classmethod", "staticmethod", "property", "memoryview", "__build_class__", "__import__"}
# attributes that reach a frame, its globals and so every module without a special (__...__) name: a generator's,
# coroutine's or async generator's frame and code, a traceback's frame, a frame's globals, builtins and caller
PY_FRAME_ATTR = re.compile(r"(?:gi|cr|ag|f|tb|co)_[a-z_]+")
# the functions of os that start a program, which py_declaration_problems verifies PY_MODULE_NAMES does not hold
PY_OS_EXEC = {"system", "popen", "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe",
              "fexecve", "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
              "posix_spawn", "posix_spawnp", "startfile", "fork", "forkpty"}
# programs whose arguments can be code; in a launcher shell script they take no value built at run time, except awk's
# -v NAME=value (data)
SH_CODE_PROGRAMS = {"awk", "gawk", "mawk", "nawk", "sed", "perl", "python", "python3", "ruby", "node", "php", "lua",
                    "tclsh", "expect"}
# The one foreign library a launcher script may call, and only in one function (feature 0009 R-10): GLib's lookup of a
# desktop entry by its identifier, the question gtk-launch asks, to know which file it will start. ctypes stays banned
# everywhere else; here it may load only this library by this name, take only these symbols (none of them runs a
# command) and these two types, and the symbols only be called or given their restype and argtypes.
PY_FFI_FUNCTION = "glib_entry_file"
PY_FFI_LIBRARY = "libgio-2.0.so.0"
PY_FFI_SYMBOLS = {"g_desktop_app_info_new", "g_desktop_app_info_get_filename", "g_object_unref"}
PY_FFI_TYPES = {"c_void_p", "c_char_p"}
PY_FFI_SETTABLE = {"restype", "argtypes"}
# shell words that start the program named after them
SH_WRAPPERS = {"exec", "command", "builtin", "env", "sudo", "doas", "pkexec", "run0", "nohup", "setsid", "timeout",
               "nice", "ionice", "stdbuf", "flock", "chrt", "taskset", "xargs", "systemd-run", "flatpak-spawn",
               "unshare", "time", "firejail"}
SH_KEYWORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "[[", "]]", "esac"}


def unescape(text):
    return re.sub(r"\\(.)", r"\1", text, flags=re.S)


def split_string(raw):
    """A string's text (without its quotes) as (template, interpolations): the template is the text, unescaped, with
    every ${...} replaced by \\x01; the interpolations are the expressions inside the ${...}."""
    lits, interps, piece = [], [], []
    i = 0
    while i < len(raw):
        if raw[i] == "\\":
            piece.append(raw[i:i + 2])
            i += 2
        elif raw.startswith("${", i):
            k = scan_expr(raw, i + 1)
            interps.append(raw[i + 2:k])
            lits.append("".join(piece))
            piece = []
            i = k + 1
        else:
            piece.append(raw[i])
            i += 1
    lits.append("".join(piece))
    return "\x01".join(unescape(p) for p in lits), interps


def parse_path(text):
    """'.sinks[].id' -> ('sinks', IDX, 'id')"""
    return tuple(IDX if s == "[]" else s[1:] for s in re.findall(r"\[\]|\.[A-Za-z_][A-Za-z0-9_-]*", text))


def fmt_path(path):
    return "".join(IDX if s == IDX else "." + s for s in path)


def positionals(items):
    """The items of a form that are not :key value pairs."""
    out = []
    i = 0
    while i < len(items):
        x = items[i]
        if not is_form(x) and x[0] == "sym" and x[1].startswith(":"):
            i += 2
            continue
        out.append(x)
        i += 1
    return out


def positional_problems(text):
    """Why a shell text reads a positional parameter unsafely: outside double quotes, or inside a command
    substitution. Nothing when it reads none."""
    probs = []
    seen = False
    stack = [None]   # the quoting at each level of $( ) nesting: None or '"'
    i = 0
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if stack[-1] is None and c == "'":
            j = text.find("'", i + 1)
            if j < 0:
                probs.append("an unterminated single quote")
                break
            i = j + 1
            continue
        if text.startswith("$(", i):
            stack.append(None)
            i += 2
            continue
        if c == ")" and stack[-1] is None and len(stack) > 1:
            stack.pop()
            i += 1
            continue
        if c == '"':
            stack[-1] = None if stack[-1] == '"' else '"'
            i += 1
            continue
        m = POSITIONAL.match(text, i)
        if m:
            seen = True
            if len(stack) > 1:
                probs.append(f"{m.group(0)} is read inside a command substitution")
            elif stack[-1] != '"':
                probs.append(f"{m.group(0)} is read outside double quotes")
            i = m.end()
            continue
        i += 1
    if not seen:
        return []
    if "`" in text:
        probs.append("a backquote in a command that reads a positional parameter")
    if stack[-1] == '"' or len(stack) > 1:
        probs.append("an unterminated quote or command substitution")
    return probs


class Origins:
    """Where the values of eww.yuck come from: a value is a set of origins, each one of
         ("lit", text)                      text written in eww.yuck (strings are templates, see split_string)
         ("g", variable, path)              a read of a defvar, defpoll, deflisten or EWW_* variable
         ("win", window, parameter, path)   a read of a window's parameter (given by a script with --arg)
         ("param", widget, parameter, path) a widget's parameter: replaced by what its callers pass
         ("bad", reason)                    anything the check cannot follow: never safe"""

    def __init__(self, forms):
        self.globals = {}
        self.widgets = {}
        self.windows = {}
        for f in forms:
            h = head(f)
            items = f[1]
            if len(items) < 2 or is_form(items[1]) or items[1][0] != "sym":
                continue
            name = items[1][1]
            if h in ("defvar", "defpoll", "deflisten"):
                pos = [x for x in positionals(items[2:]) if not is_form(x)]
                self.globals.setdefault(name, []).append((h, pos[-1][1] if pos and pos[-1][0] == "str" else None))
            elif h in ("defwidget", "defwindow"):
                params, body = [], items[2:]
                if len(items) > 2 and is_form(items[2]) and items[2][0] == "vec":
                    params = [t[1].lstrip("?") for t in items[2][1] if not is_form(t)]
                    body = items[3:]
                (self.widgets if h == "defwidget" else self.windows).setdefault(name, []).append((params, body))
        self.params = {}

    def bound(self, name, binding):
        defs = self.globals.get(name, [])
        return len(defs) == 1 and defs[0] == binding

    def base_env(self):
        env = {b: ("global",) for b in EWW_BUILTIN_VARS}
        env.update({g: ("global",) for g in self.globals})
        return env

    @staticmethod
    def extend(o, path):
        if o[0] in ("lit", "bad") or not path:
            return o
        if o[0] == "g":
            new = o[2] + path
        else:
            new = o[3] + path
        if len(new) > MAX_PATH:
            return ("bad", "a path longer than the check follows")
        return (o[0], o[1], o[2], new) if o[0] != "g" else ("g", o[1], new)

    def expand(self, origins):
        out = set()
        for o in origins:
            if o[0] == "param":
                out |= {self.extend(p, o[3]) for p in self.params.get((o[1], o[2]), ())}
            else:
                out.add(o)
        return out

    def resolve(self, name, path, env):
        b = env.get(name)
        if b is None:
            return {("bad", f"'{name}' is not defined here")}
        if b[0] == "global":
            return {("g", name, path)}
        if b[0] == "param":
            return self.expand({("param", b[1], b[2], path)})
        if b[0] == "winparam":
            return {("win", b[1], b[2], path)}
        return {self.extend(o, (IDX,) + path) for o in self.value(b[1], b[2])}

    def string(self, raw, env):
        template, interps = split_string(raw)
        out = {("lit", template)}
        for e in interps:
            out |= self.expr(e, env)
        return out

    def value(self, tok, env):
        """The origins of an attribute value."""
        if is_form(tok):
            return {("bad", "a form given as a value")}
        kind, text = tok[0], tok[1]
        if kind == "str":
            return self.string(text, env)
        if kind == "expr":
            return self.expr(text, env)
        if re.fullmatch(r"-?\d+(\.\d+)?", text) or text in LITERAL_SYMS:
            return {("lit", text)}
        if IDENT.fullmatch(text):
            return self.resolve(text, (), env)
        return {("bad", f"the symbol {text}, which the check cannot read")}

    def expr(self, text, env):
        """The origins of a simplexpr: every string, number and read in it (a condition included)."""
        out = set()
        i = 0
        operand = False   # the last token ended an operand: a '[' or '.' now applies to a computed value
        while i < len(text):
            c = text[i]
            if c.isspace():
                i += 1
                continue
            if c in "\"'`":
                j = i + 1
                while j < len(text) and text[j] != c:
                    if text[j] == "\\":
                        j += 2
                    elif text.startswith("${", j):
                        j = scan_expr(text, j + 1) + 1
                    else:
                        j += 1
                if j >= len(text):
                    return out | {("bad", "an unterminated string in an expression")}
                out |= self.string(text[i + 1:j], env)
                i, operand = j + 1, True
                continue
            if c.isdigit():
                m = re.match(r"\d+(\.\d+)?", text[i:])
                out.add(("lit", m.group(0)))
                i, operand = i + len(m.group(0)), True
                continue
            if c.isascii() and (c.isalpha() or c == "_"):
                name = IDENT.match(text, i).group(0)
                i += len(name)
                if text[i:].lstrip().startswith("("):
                    if name not in PURE_FUNCTIONS:
                        out.add(("bad", f"the function {name}()"))
                    operand = False
                    continue
                path = []
                while True:
                    m = re.compile(r"\s*\??\.\s*([A-Za-z_][A-Za-z0-9_-]*)").match(text, i)
                    if m:
                        path.append(m.group(1))
                        i = m.end()
                        continue
                    m = re.compile(r"\s*\[").match(text, i)
                    if not m:
                        break
                    start = m.end() - 1
                    end = scan_brackets(text, start)
                    if end is None:
                        return out | {("bad", "an unclosed '[' in an expression")}
                    inner = text[start + 1:end].strip()
                    lit = re.fullmatch(r"(['\"`])([A-Za-z_][A-Za-z0-9_-]*)\1", inner)
                    if lit:
                        path.append(lit.group(2))
                    elif re.fullmatch(r"\d+", inner):
                        path.append(IDX)
                    else:
                        path.append(IDX)
                        out |= self.expr(inner, env)
                    i = end + 1
                if name in LITERAL_SYMS and not path:
                    out.add(("lit", name))
                else:
                    out |= self.resolve(name, tuple(path), env)
                operand = True
                continue
            if c.isalpha():
                out.add(("bad", f"the character {c!r} in an expression"))
                i += 1
                continue
            if (c == "." or text.startswith("?.", i)) and operand:
                out.add(("bad", "a field of a computed value"))
            elif c == "[" and operand:
                out.add(("bad", "an index of a computed value"))
            operand = c in ")]"
            i += 1
        return out


def scan_brackets(text, i):
    """text[i] is '['; the index of the matching ']', or None."""
    depth = 0
    j = i
    while j < len(text):
        c = text[j]
        if c in "\"'`":
            j += 1
            while j < len(text) and text[j] != c:
                j += 2 if text[j] == "\\" else 1
        elif c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                return j
        j += 1
    return None


def walk_scope(form, env, scope, visit):
    """visit(form, env, scope) for `form` and every form inside it; a for variable is in scope in the for's body."""
    items = form[1]
    if head(form) == "for" and len(items) >= 4 and not is_form(items[1]) and items[1][0] == "sym" \
            and not is_form(items[2]) and items[2][1] == "in":
        visit(form, env, scope)
        inner = dict(env)
        inner[items[1][1]] = ("for", items[3], env)
        for x in items[4:]:
            if is_form(x):
                walk_scope(x, inner, scope, visit)
        return
    visit(form, env, scope)
    for x in items:
        if is_form(x):
            walk_scope(x, env, scope, visit)


def lexical_problems(src):
    """(pos, reason) where eww may read eww.yuck otherwise than this check."""
    out = []
    for kind, text, pos in tokenize(src):
        if kind != "sym":
            continue
        if "'" in text or "`" in text:
            out.append((pos, f"[lexical] a quote outside a double-quoted string ({text}): eww may read a string where "
                             "this check reads a symbol"))
        end = pos + len(text)
        if end < len(src) and src[end] == ";":
            out.append((pos, f"[lexical] a ';' glued to {text}: eww may read the rest of the line where this check "
                             "reads a comment"))
    return out


# ── a widget starts no application that its time limit stops (R-57) ──
# The widget program runs a command attribute with `sh -c` and, at the widget's :timeout, stops the process it started: an
# application that is that process, or that the shell waits for, ends there. The rule: a program that a command starts is
# one that ends by itself at once (below), a script of the session, or is detached (`PROGRAM ... &`, or `setsid -f PROGRAM`).
# The two scripts that start applications detach them: launch (launch_detach_problems), and apps, whose Popen is a
# process of its own (test_apps.py and try-dock-start.sh judge what runs).
WIDGET_SHORT = {"eww", "swaymsg", "wpctl", "makoctl", "playerctl", "brightnessctl", "ink-layout", "ink-scratch"}
# a script of the session, by its plain name: a path that goes on from the scripts' folder (`..`) names any program
WIDGET_SCRIPT = re.compile(re.escape(SCRIPTS_HOME) + r"[A-Za-z0-9_-]+")


def sh_segments(src):
    """The simple commands of a shell text, its substitutions included: (words, the operator that ends each)."""
    toks, _, subs = sh_lex(src)
    out = []
    for t in [toks] + subs:
        words, skip = [], False
        for kind, val, dyn, line in t + [("op", "\n", False, 0)]:
            if kind == "op" and val in SH_SPLIT:
                out.append((words, val))
                words, skip = [], False
            elif kind == "op":
                skip = True     # a redirection: its target is not a word of the command
            elif skip:
                skip = False
            else:
                words.append((val, dyn, line))
    return out


def widget_start_problems(command):
    """Why a widget's command (an interpolation is the character \\1) could start an application that its limit stops."""
    out = []
    for words, end in sh_segments(command):
        plain = [None if dyn or "\x01" in raw else sh_plain(raw) for raw, dyn, _ in words]
        if not plain or end == "&" or plain[0] in WIDGET_SHORT or plain[:2] == ["setsid", "-f"] \
                or WIDGET_SCRIPT.fullmatch(words[0][0]):
            continue
        shown = words[0][0].replace("\x01", "${...}")
        out.append(f"[R-57] it starts {shown}, which is not a command that ends at once (WIDGET_SHORT) nor a script of the "
                   "session, and is not detached (`... &`, or `setsid -f ...`): the widget's time limit would stop it")
    return out


# in scripts/launch, the refusal of R-54, after which stand the applications and nothing else
LAUNCH_APPLICATIONS = "\nin_runtime true || exit 0\n"


def launch_detach_problems(src):
    """Why scripts/launch could start an application that is the process of the widget's command: after the refusal of
    R-54, a command is `[NAME=value] exec setsid -f PROGRAM ...`, or `command -v PROGRAM` as a condition; nothing else."""
    if src.count(LAUNCH_APPLICATIONS) != 1:
        return ["[R-57] the line `in_runtime true || exit 0`, which stands before the applications, is not there once"]
    out, depth = [], 0
    for words, end in sh_segments(src.split(LAUNCH_APPLICATIONS)[1]):
        plain = [None if dyn else sh_plain(raw) for raw, dyn, _ in words]
        depth += (end == "(") - (end == ")")
        pattern = depth < 0         # a `)` that no `(` opened ends the pattern of one of the lines of a `case`
        depth = max(depth, 0)
        if words and words[0][0] == "case" or pattern and len(words) == 1:
            continue
        while plain and (plain[0] in SH_KEYWORDS or re.match(r"[A-Za-z_][A-Za-z0-9_]*=", words[0][0])):
            plain, words = plain[1:], words[1:]
        if plain and not (plain[:3] == ["exec", "setsid", "-f"] and len(plain) > 3 and plain[3]
                          and not plain[3].startswith("-")) \
                and not (plain[:2] == ["command", "-v"] and len(plain) == 3):
            out.append(f"[R-57] {' '.join(w for w, _, _ in words)}: an application is started by `exec setsid -f PROGRAM`, "
                       "so that it is not the process that the widget's time limit stops")
    return out


def scope_name(scope):
    return f"{'widget' if scope[0] == 'defwidget' else 'window' if scope[0] == 'defwindow' else 'top level'} " \
           f"{scope[1]}".rstrip()


def yuck_shell_reasons(src, scripts, exceptions=(), pending=(), strict=True, real=False, starts=False):
    """(reasons, pending notices, commands checked) for one eww.yuck source. `scripts` are the file names of
    ~/.config/eww/scripts/; `real` adds the checks of the declarations and lists against the whole file; `starts`,
    the rule of R-57 on what a command starts."""
    reasons, notices = [], []
    at = lambda pos: f"eww.yuck:{line_of(src, pos)}"  # noqa: E731
    try:
        forms = [f for f in parse(src) if is_form(f)]
    except YuckError as e:
        return [f"eww.yuck: {e}"], [], 0
    reasons += [f"{at(p)}: {m}" for p, m in lexical_problems(src)]
    o = Origins(forms)
    for f in forms:
        h = head(f)
        if h == "include":
            reasons.append(f"{at(f[2])}: [R-29] include: another widget file, which this check does not read")
        if h in ("defvar", "defpoll", "deflisten"):
            for x in positionals(f[1][2:]):
                if is_form(x) or x[0] == "expr" or (x[0] == "str" and "${" in x[1]):
                    reasons.append(f"{at(f[2])}: [R-29] the command or value of a variable is not a plain string: "
                                   "it would carry a value into a command")
        for w in walk(f):
            if head(w) == "literal":
                reasons.append(f"{at(w[2])}: [R-29] a literal widget: its content is eww.yuck written at run time, "
                               "which this check cannot read")
    base = o.base_env()
    scopes = []
    for f in forms:
        h = head(f)
        items = f[1]
        if h in ("defwidget", "defwindow") and len(items) > 1 and not is_form(items[1]):
            name = items[1][1]
            params = [t[1].lstrip("?") for t in items[2][1] if not is_form(t)] \
                if len(items) > 2 and is_form(items[2]) and items[2][0] == "vec" else []
            env = dict(base)
            env.update({p: ("param" if h == "defwidget" else "winparam", name, p) for p in params})
            has_vec = len(items) > 2 and is_form(items[2]) and items[2][0] == "vec"
            body = [x for x in (items[3:] if has_vec else items[2:]) if is_form(x)]
            scopes.append(((h, name), env, body))
        elif h not in ("defvar", "defpoll", "deflisten", "include"):
            scopes.append((("top", ""), base, [f]))

    # what each widget parameter may hold: what every caller passes, until nothing changes
    def collect(form, env, scope):
        nonlocal changed
        callee = head(form)
        if callee not in o.widgets:
            return
        names = {p for params, _ in o.widgets[callee] for p in params}
        items = form[1]
        for i, x in enumerate(items[1:-1], 1):
            if not is_form(x) and x[0] == "sym" and x[1].startswith(":") and x[1][1:] in names:
                new = o.expand(o.value(items[i + 1], env))
                have = o.params.setdefault((callee, x[1][1:]), set())
                if not new <= have:
                    have |= new
                    changed = True
    for _ in range(64):
        changed = False
        for scope, env, body in scopes:
            for b in body:
                walk_scope(b, env, scope, collect)
        if not changed:
            break
    else:
        return [f"eww.yuck: [R-29] the values of the widget parameters do not settle"], [], 0

    used_decl, used_exc, used_pending = set(), set(), set()
    count = 0

    def safe(origin):
        if origin[0] == "lit":
            return True
        if origin[0] == "g":
            decl = SAFE_FIELDS.get(origin[1])
            if decl and o.bound(origin[1], decl[0]) and fmt_path(origin[2]) in decl[1]:
                used_decl.add((origin[1], fmt_path(origin[2])))
                return True
            return False
        if origin[0] == "win":
            if (origin[1], origin[2]) in SAFE_WINDOW_PARAMS and not origin[3]:
                used_decl.add((origin[1], origin[2]))
                return True
        return False

    def described(origin):
        if origin[0] == "g":
            return origin[1] + fmt_path(origin[2])
        if origin[0] == "win":
            return f"the parameter {origin[2]} of the window {origin[1]}{fmt_path(origin[3])}"
        return origin[1]

    def check(form, env, scope):
        nonlocal count
        items = form[1]
        widget = head(form)
        for i, x in enumerate(items[1:], 1):
            if is_form(x) or x[0] != "sym" or not COMMAND_ATTR.fullmatch(x[1]):
                continue
            attr = x[1]
            count += 1
            where = f"{at(x[2])}: {attr} of ({widget}) in {scope_name(scope)}"
            v = items[i + 1] if i + 1 < len(items) else None
            local = []
            if v is None:
                reasons.append(f"{where}: [R-29] a command attribute without a value")
                continue
            raw = "(...)" if is_form(v) else v[1] if v[0] != "expr" else "{" + v[1] + "}"
            if is_form(v) or (v[0] == "sym" and not (IDENT.fullmatch(v[1]) or v[1] in LITERAL_SYMS)):
                local.append("[R-29] the value is not a string, an expression or a name: the check cannot read it")
                origins = set()
            else:
                origins = o.expand(o.value(v, env))
            lits = [t for kind, t, *_ in [p for p in origins if p[0] == "lit"]]
            if any("{" in t or "}" in t for t in lits):
                local.append("[R-28] it holds a brace: the widget program's value placeholder ({}, {0}) or a piece of "
                             "one; a command reads the widget's value as \"$1\"")
            unsafe = {described(p) for p in origins if not safe(p)}
            if unsafe:
                key = (scope, attr, raw)
                exc = next((e for e in exceptions if (e[1], e[2], e[3]) == key), None)
                if exc and unsafe <= exc[4] and all(o.bound(r.split("[")[0].split(".")[0],
                                                            EXCEPTION_SOURCES.get(r.split("[")[0].split(".")[0]))
                                                    for r in unsafe):
                    used_exc.add(key)
                else:
                    for u in sorted(unsafe):
                        local.append(f"[R-29] it reads {u}, which is not a field declared safe (SAFE_FIELDS: integer "
                                     "identifiers, numbers, booleans, the token) nor text written in eww.yuck")
            texts = set(lits)
            if v is not None and not is_form(v) and v[0] == "str":
                texts.add(split_string(v[1])[0])
            for t in sorted(texts):
                for p in positional_problems(t):
                    local.append(f"[positional] {p}")
            if (widget, attr) in TEXT_ATTRS:
                if is_form(v) or v[0] != "str":
                    local.append("[value-text] the widget program passes text to this command: it must be one string")
                else:
                    template, interps = split_string(v[1])
                    m = TEXT_COMMAND.fullmatch(template)
                    if not m or m.group(1) not in scripts:
                        local.append("[value-text] the widget program passes text to this command: it must be one call "
                                     f"of a script of {SCRIPTS_HOME} whose words are plain words or exactly \"$1\"")
                    for e in interps:
                        for p in o.expand(o.expr(e, env)):
                            if p[0] == "lit" and not re.fullmatch(PLAIN_WORD, p[1]):
                                local.append(f"[value-text] an interpolation gives {p[1]!r}, which is not a plain word")
            if widget == "input":
                if is_form(v) or v[0] != "str" or split_string(v[1])[1] \
                        or not INPUT_COMMAND.fullmatch(split_string(v[1])[0]):
                    local.append("[R-42] a command of an input: the input's text goes only to the launcher's script, "
                                 "as the one separate word \"$1\" after `search` or `run` "
                                 "(~/.config/eww/scripts/apps search \"$1\", or run, setsid -f allowed first)")
            if scope[0] == "defwidget" and scope[1] in LAUNCHER_WIDGETS:
                for t in lits:
                    for word in re.findall(r"[A-Za-z0-9_.-]+", t):
                        if word in INPUT_PROGRAMS:
                            local.append(f"[R-38] the launcher starts the input program {word}")
            if starts:
                # the command as written when it is a string; else every string it can be (a condition's own included)
                for t in sorted({split_string(v[1])[0]} if not is_form(v) and v[0] == "str" else set(lits)):
                    local.extend(widget_start_problems(t))
            key = (scope, attr, raw)
            if key in pending:
                used_pending.add(key)
                if not strict:
                    notices.extend(f"{where}: {m}" for m in local if m.startswith(PENDING_TAGS))
                    local = [m for m in local if not m.startswith(PENDING_TAGS)]
            reasons.extend(f"{where}: {m}" for m in dict.fromkeys(local))

    for scope, env, body in scopes:
        for b in body:
            walk_scope(b, env, scope, check)
    for e in exceptions:
        if (e[1], e[2], e[3]) not in used_exc:
            reasons.append(f"eww.yuck: [R-30] the exception of finding {e[0]} for {e[2]} in {scope_name(e[1])} "
                           f"({e[3]}) matches no command that needs it: remove it from EXCEPTIONS")
    if real:
        for name, (binding, paths) in SAFE_FIELDS.items():
            if not o.bound(name, binding):
                reasons.append(f"eww.yuck: [R-29] SAFE_FIELDS declares {name} as ({binding[0]} {name} ... "
                               f"\"{binding[1]}\"), which eww.yuck does not define exactly once that way")
            for p in paths:
                if (name, p) not in used_decl:
                    reasons.append(f"eww.yuck: [R-29] SAFE_FIELDS declares {name}{p}, which no command reads: "
                                   "remove it")
        for (window, param) in SAFE_WINDOW_PARAMS:
            if (window, param) not in used_decl:
                reasons.append(f"eww.yuck: [R-29] SAFE_WINDOW_PARAMS declares {param} of the window {window}, which "
                               "no command reads: remove it")
        for key in pending:
            if key not in used_pending:
                reasons.append(f"eww.yuck: PENDING_T3 lists {key[1]} in {scope_name(key[0])} ({key[2]}), which is no "
                               "longer a command of eww.yuck: remove it from the list")
    return reasons, notices, count


def declaration_problems():
    """Reasons why the lists of this rule are not what R-29 and R-30 allow."""
    out = []
    for name, (binding, paths) in SAFE_FIELDS.items():
        if name in NEVER_SAFE_VARIABLES:
            out.append(f"[R-29] SAFE_FIELDS declares {name}, which is never safe")
        for p, kind in paths.items():
            steps = parse_path(p)
            if fmt_path(steps) != p:
                out.append(f"[R-29] SAFE_FIELDS: {name}{p} is not a path")
            if kind not in SAFE_KINDS:
                out.append(f"[R-29] SAFE_FIELDS: {name}{p} holds '{kind}', not one of {sorted(SAFE_KINDS)}")
            if any(s in NEVER_SAFE_FIELDS for s in steps):
                out.append(f"[R-29] SAFE_FIELDS declares {name}{p}, a name, which is never safe")
    for key, kind in SAFE_WINDOW_PARAMS.items():
        if kind not in SAFE_KINDS:
            out.append(f"[R-29] SAFE_WINDOW_PARAMS: {key} holds '{kind}'")
    for e in EXCEPTIONS:
        if e[0] != "0008" or not e[4] <= FINDING_0008_READS:
            out.append(f"[R-30] the exception {e[1:4]} is not a workspace or output name of finding 0008")
    return out


# ── the bytes of the session's scripts (R-56) ──
# Threat model: a change to a script that a reviewer and this check read one way, and the program that runs it another.
# The rules of this file judge a script's text, so its bytes must have one reading only. Refused in every script of the
# session, whatever its language (so that the rule rests on no guess of the language), with no way to allow one:
#   - a coding line, which makes Python decode the file by it (`raw_unicode_escape` turns \u000a in a comment into a line
#     feed, and what follows runs), utf-8 included: what Python takes for one, on either of its first two lines, a form
#     feed before the comment included. Python passes over the second line when the first holds code; this rule does not;
#   - a carriage return, which Python ends a line at (the shell does not), and which a first line gives to the kernel;
#   - a null character, which the shell drops (e<null>val is eval);
#   - a byte order mark, which Python drops and the kernel does not (the first line is then no longer read);
#   - a byte that is not valid UTF-8: the check cannot decode it, so what it would judge is not what is there.
# Python's own rule (PEP 263, tokenize.cookie_re), on bytes; its `[ \t\f]*` holds the form feed
CODING_LINE = re.compile(rb"[ \t\f]*#.*?coding[:=][ \t]*[-_.a-zA-Z0-9]+")
CR, NUL, BOM = b"\r", b"\0", b"\xef\xbb\xbf"
SESSION_FILES = "build_files/system_files"
# the folders whose every file is a script of the session; elsewhere, a file that begins like a script, is named as one
# or may be executed
SESSION_SCRIPT_DIRS = (SKEL + "/eww/scripts", SESSION_FILES + "/usr/bin")
SCRIPT_NAMES = (".sh", ".bash", ".fish", ".py")


def script_byte_problems(data):
    """Why the program that runs a script (its bytes, `data`) could read something else than this check does."""
    out = []

    def line(at):
        return data.count(b"\n", 0, at) + 1

    if data.startswith(BOM):
        out.append("[R-56] line 1: a byte order mark, which Python drops and the kernel does not")
    for n, text in enumerate(data.split(b"\n")[:2], 1):
        if CODING_LINE.match(text.removeprefix(BOM) if n == 1 else text):
            out.append(f"[R-56] line {n}: a coding line, by which Python decodes the script otherwise than this check "
                       "(utf-8 is what it takes without one)")
    if CR in data:
        out.append(f"[R-56] line {line(data.index(CR))}: a carriage return, which ends a line for Python and not for the "
                   "shell")
    if NUL in data:
        out.append(f"[R-56] line {line(data.index(NUL))}: a null character, which the shell drops")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as e:
        out.append(f"[R-56] line {line(e.start)}: a byte that is not valid UTF-8 (0x{data[e.start]:02x}), which this check "
                   "cannot read")
    return out


def session_scripts(root):
    """The scripts of the session, as paths from `root`: see SESSION_SCRIPT_DIRS. A link to a folder counts as one, so
    that it is refused: what it leads to is not read."""
    out = []
    for dirpath, dirs, files in os.walk(os.path.join(root, SESSION_FILES)):
        out += [os.path.relpath(p, root) for p in (os.path.join(dirpath, d) for d in dirs) if os.path.islink(p)]
        whole = os.path.relpath(dirpath, root).startswith(SESSION_SCRIPT_DIRS)
        for f in files:
            path = os.path.join(dirpath, f)
            if not whole and not f.endswith(SCRIPT_NAMES):
                if not os.path.isfile(path):
                    continue
                with open(path, "rb") as fh:
                    if b"#!" not in fh.read(8) and not os.stat(path).st_mode & 0o111:   # `#!` after a byte order mark too
                        continue
            out.append(os.path.relpath(path, root))
    return sorted(out)


# ── the first line of the session's programs (R-58) ──
# Threat model: the kernel runs what a program's first line names, with one argument: `#!/bin/bash /path/to/other` runs
# another file and never reads the script that this check judged, and an option changes how the script is read. So the
# whole first line, in bytes, is one of a closed list. A program is every file that session_scripts returns except the
# files of SOURCED_FILES, which a shell reads into itself: they are listed by their path, may not be executable and may
# not begin with `#!`. A new file is thus a program until it is added to that list on purpose. The launcher's scripts are
# held to one line each (launcher_script_problems).
SH_FIRST_LINE = b"#!/bin/bash"
PY_FIRST_LINES = (b"#!/usr/bin/env python3", b"#!/usr/bin/python3", PY_FIRST_LINE.encode())
FIRST_LINES = (SH_FIRST_LINE,) + PY_FIRST_LINES
SOURCED_FILES = (SESSION_FILES + "/etc/profile.d/ink-ssh.sh", SESSION_FILES + "/usr/share/fish/vendor_conf.d/ink-ssh.fish")


def first_line(data):
    return data.split(b"\n", 1)[0]


def first_line_problems(rel, data, executable):
    """Why the first line of a script (its path from the root, its bytes, whether it may be executed) is refused."""
    first = first_line(data)
    if rel in SOURCED_FILES:
        return ["[R-58] a file listed as only sourced (SOURCED_FILES) that may be executed or begins with #!"] \
            if executable or first.startswith(b"#!") else []
    if first in FIRST_LINES:
        return []
    return [f"[R-58] line 1: {first[:80]!r} is not one of the first lines of a program of the session "
            f"({', '.join(f.decode() for f in FIRST_LINES)}): the kernel would run something that this check does not read; a "
            "file that is only sourced is listed in SOURCED_FILES of check-look.py"]


# ── the locale of the session's scripts (R-59) ──
# Threat model: bash reads its script in its own locale, and an assignment changes it from the next line on. In a
# multi-byte character set other than UTF-8 the second byte of a character can be a backslash or a quote, so bash ends a
# line or a string elsewhere than this check does, and runs what the check read as an argument. The names, found as text
# anywhere in a script, comments included (to tell a comment is already to read the script as bash would):
#   - LC_ALL, LC_CTYPE and LANG choose the character set; every LC_... is held to the rule, since each sets a locale;
#   - LOCPATH names the folder the locales are loaded from, and GCONV_PATH the one of the character set converters: a
#     locale named UTF-8 can then be another one. No use of them is accepted;
#   - BASH_ENV names a file that every bash started afterwards runs first, a locale line included. No use is accepted;
#   - setlocale is the function itself (Python's locale module). No use is accepted;
#   - LANGUAGE chooses the translation of messages only, never the character set. It is refused with LANG, whose name it
#     holds, rather than told apart from it.
# A mention stands only in one of the forms below, with a value written there; any other is refused, so that a way to set
# a variable that is not thought of here (read, printf -v, a loop, ${x:=...}, a name reference) is refused too.
LOCALE_NAME = re.compile(r"LC_|LANG|LOCPATH|GCONV_PATH|BASH_ENV|setlocale")
LOCALE_SET = r"(?:LC_[A-Z]+|LANG)"
LOCALE_VALUE = r"(?:C|C\.(?:UTF-8|utf8)|[a-z]{2,3}_[A-Z]{2}\.(?:UTF-8|utf8))"
# shell: NAME=VALUE, one or several, where a command begins (not after `((`, which is arithmetic), or just after
# `export` or `env` there
SH_LOCALE_FORMS = (re.compile(rf"(?:^|(?<!\\)[;&|]|(?<![\\(])\()[ \t]*(?:(?:export|env)[ \t]+)?{LOCALE_SET}={LOCALE_VALUE}"
                              rf"(?:[ \t]+{LOCALE_SET}={LOCALE_VALUE})*(?=[ \t;&|)]|$)"),)
# Python: an item of a dictionary, a keyword argument, or an assignment to an item that is a line of its own
PY_LOCALE_FORMS = (re.compile(rf"""(["']){LOCALE_SET}\1[ \t]*:[ \t]*(["']){LOCALE_VALUE}\2(?=[ \t]*[,}}])"""),
                   re.compile(rf"""(?<![\w.]){LOCALE_SET}[ \t]*=[ \t]*(["']){LOCALE_VALUE}\1(?=[ \t]*[,)])"""),
                   re.compile(rf"""\[(["']){LOCALE_SET}\1\][ \t]*=[ \t]*(["']){LOCALE_VALUE}\2[ \t]*$"""))


def joined_lines(src):
    """[(number of its first line, text)]: the lines of a script, those continued by a backslash joined."""
    out, start, text = [], 1, ""
    for n, line in enumerate(src.split("\n"), 1):
        if not text:
            start = n
        if line.endswith("\\"):
            text += line[:-1]
            continue
        out.append((start, text + line))
        text = ""
    return out + ([(start, text)] if text else [])


def bare(text):
    """A shell text without its quotes and backslashes: a name written in pieces (L''C_ALL, LC\\_ALL) is whole in it."""
    return re.sub(r"['\"\\]", "", text)


def locale_problems(src, python):
    """Why a script of the session (its text, whether it is Python) could set a locale other than C or UTF-8."""
    out = []

    def refuse(n, how):
        out.append(f"[R-59] line {n}: {how}: a locale variable is only given `C` or a UTF-8 locale written there, "
                   + ('as {"LC_ALL": "C"}, LC_ALL="C" or [...]["LC_ALL"] = "C"' if python else
                      "as `LC_ALL=C` where a command begins, alone or after `export` or `env`")
                   + "; in another locale the shell reads a script otherwise than this check")

    for n, line in joined_lines(src):
        known = [m.span() for form in (PY_LOCALE_FORMS if python else SH_LOCALE_FORMS) for m in form.finditer(line)]
        names = list(LOCALE_NAME.finditer(line))
        bad = next((m for m in names if not any(a <= m.start() and m.end() <= b for a, b in known)), None)
        # Python reads an identifier in its normal form, so a name in letters that look otherwise is the same name
        whole = unicodedata.normalize("NFKC", line) if python else line
        if bad:
            refuse(n, f"{bad.group()} in a form that the check does not know")
        elif max(len(LOCALE_NAME.findall(whole)), len(LOCALE_NAME.findall(bare(whole)))) > len(names):
            refuse(n, "the name of a locale variable written in pieces")
    if python and not out:
        try:
            tree = ast.parse(src)
        except (SyntaxError, ValueError, RecursionError) as e:
            return [f"[R-59] the check cannot read this Python: {type(e).__name__}"]
        for node in ast.walk(tree):     # a string whose value holds a name that its text does not: escapes, pieces
            if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
                value = node.value if isinstance(node.value, str) else node.value.decode("latin-1")
                names = len(LOCALE_NAME.findall(value))
                if names and names > len(LOCALE_NAME.findall(ast.get_source_segment(src, node) or "")):
                    refuse(node.lineno, "the name of a locale variable written in pieces")
    return out


def session_script_problems(root):
    """(the scripts read, why one of them could be read otherwise by the program that runs it)."""
    files, out = session_scripts(root), []
    for rel in files:
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            out.append(f"{rel}: [R-56] not a regular file: the check cannot read it")
            continue
        with open(path, "rb") as fh:
            data = fh.read()
        probs = script_byte_problems(data)
        text_read = not probs           # bytes with two readings are not judged further as text
        probs += first_line_problems(rel, data, bool(os.stat(path).st_mode & 0o111))
        if text_read:
            probs += locale_problems(data.decode("utf-8"), first_line(data) in PY_FIRST_LINES)
        out += [f"{rel}: {p}" for p in probs]
    return files, out


# ── the launcher's scripts (R-31, R-38) ──
# What the R-31 check of the launcher's Python script (scripts/apps) reads: its syntax tree, parsed, never run. It
# refuses, by allow lists and not by ban lists (finding M-2 of plan 0009's re-check T-12):
#   - a module outside PY_MODULE_NAMES, a module imported other than by `import NAME`, a module's name bound to anything
#     else, and any use of a module's name other than as the root of one of its dotted names in PY_MODULE_NAMES, read
#     whole (so no module is reached through another: `glob.os`, `os.path.os`, `tempfile._os`, `x.sys.modules`);
#   - a built-in name outside PY_BUILTINS, a special name (__...__) outside PY_DUNDER_NAMES, a special attribute, an
#     attribute that reaches a frame (PY_FRAME_ATTR), so no module is reached through a frame, a loader or a built-in;
#   - any kind of syntax outside PY_NODES, a decorator, an attribute whose name begins with `_` (private or special) on
#     any value, a class that holds more than a docstring (finding F-1 of plan 0009's re-check T-16);
#   - a program started other than in the forms py_start_problems states (argument lists and their programs, by allow
#     lists: PY_PROGRAMS, PY_PROGRAM_FORMS, PY_SPAWN_KEYWORDS), or given the script's own file (R-55);
#   - a first line other than PY_FIRST_LINE, which holds the isolated mode the rules on modules rely on;
#   - the process environment written (os.environ is reached only as os.environ.get, os.putenv is no allowed name);
#   - ctypes outside the one declaration of PY_FFI_FUNCTION (ffi_problems).
# py_declaration_problems verifies on the running Python that the allow lists hold no module and no function that
# starts a program. What it cannot see: what a public attribute of a value other than a module (a file, a parser, a
# result) leads to, which it takes holds no module; what a file the script writes is used for (a startup file of the
# session, /proc/self/mem); what the programs of PY_PROGRAMS do with the text they are given after `--`, which is taken
# from their description.
def ffi_problems(tree, parents, func_of, ffi_import):
    """The narrow use of ctypes PY_FFI_* allow, or why a use is outside it. Every use is refused unless it has exactly
    the allowed form: one `import ctypes` in the function PY_FFI_FUNCTION; one handle `H = ctypes.CDLL(PY_FFI_LIBRARY)`
    there; H used only as `H.<symbol>` for a symbol of PY_FFI_SYMBOLS; a symbol only called, or bound to a name of that
    function that is only called or given its declaration; ctypes used only for CDLL and PY_FFI_TYPES.

    The declaration (finding L-4 of plan 0009's re-check T-7): `S.restype = T` and `S.argtypes = [T, ...]`, or both in
    one assignment of two names to two values; a restype is a type of PY_FFI_TYPES or None (never a callable, which
    ctypes would call on every return), an argtypes is a list written there of types of PY_FFI_TYPES (never a class,
    whose from_param ctypes would call on every argument); a type of PY_FFI_TYPES appears nowhere else (bound to a name,
    it would give raw memory through from_address)."""
    probs = []
    declared_types = set()   # the ctypes.<type> nodes that stand in a declaration of the allowed form

    def ffi_type(e):
        return isinstance(e, ast.Attribute) and isinstance(e.value, ast.Name) and e.value.id == "ctypes" \
            and e.attr in PY_FFI_TYPES and isinstance(e.ctx, ast.Load)

    def declaration_ok(target):
        """`target` is the stored attribute S.restype or S.argtypes: True when its value is of the allowed form."""
        asg = parents.get(target)
        if isinstance(asg, ast.Tuple):
            tup, asg = asg, parents.get(asg)
            if not (isinstance(asg, ast.Assign) and len(asg.targets) == 1 and asg.targets[0] is tup
                    and isinstance(asg.value, ast.Tuple) and len(asg.value.elts) == len(tup.elts)):
                return False
            value = asg.value.elts[tup.elts.index(target)]
        elif isinstance(asg, ast.Assign) and len(asg.targets) == 1 and asg.targets[0] is target:
            value = asg.value
        else:
            return False
        if target.attr == "restype":
            if isinstance(value, ast.Constant) and value.value is None:
                return True
            if ffi_type(value):
                declared_types.add(value)
                return True
            return False
        if isinstance(value, ast.List) and value.elts and all(ffi_type(e) for e in value.elts):
            declared_types.update(value.elts)
            return True
        return False

    def ln(n):
        return f"line {getattr(n, 'lineno', '?')}"

    imports = [n for n in ast.walk(tree) if isinstance(n, ast.Import) and any(a.name == "ctypes" for a in n.names)]
    if not imports:
        return probs
    if len(imports) != 1 or not ffi_import(imports[0]):
        return probs   # refused by the import rule itself
    f = parents[imports[0]]
    names_in = [n for n in ast.walk(tree) if isinstance(n, ast.Name)]
    handle = None
    types_seen = []
    for n in names_in:
        if n.id != "ctypes":
            continue
        a = parents.get(n)
        if func_of(n) is not f or not (isinstance(a, ast.Attribute) and a.value is n and isinstance(n.ctx, ast.Load)):
            probs.append(f"[R-31] {ln(n)}: ctypes used other than by one of its attributes in {PY_FFI_FUNCTION}")
            continue
        if a.attr in PY_FFI_TYPES:
            types_seen.append((n, a))   # judged once the declarations are known
            continue
        if a.attr != "CDLL":
            probs.append(f"[R-31] {ln(n)}: ctypes.{a.attr}, which the check does not allow")
            continue
        c = parents.get(a)
        asg = parents.get(c)
        if not (isinstance(c, ast.Call) and c.func is a and len(c.args) == 1 and not c.keywords
                and isinstance(c.args[0], ast.Constant) and c.args[0].value == PY_FFI_LIBRARY
                and isinstance(asg, ast.Assign) and asg.value is c and len(asg.targets) == 1
                and isinstance(asg.targets[0], ast.Name)):
            probs.append(f"[R-31] {ln(n)}: ctypes.CDLL other than `H = ctypes.CDLL(\"{PY_FFI_LIBRARY}\")`")
            continue
        if handle is not None:
            probs.append(f"[R-31] {ln(n)}: a second library handle")
            continue
        handle = asg.targets[0].id
    if handle is None:
        for n, a in types_seen:
            probs.append(f"[R-31] {ln(n)}: ctypes.{a.attr} with no library handle to declare")
        return probs
    aliases = set()
    for n in names_in:
        if n.id != handle:
            continue
        a = parents.get(n)
        if isinstance(n.ctx, ast.Store) and isinstance(a, ast.Assign) and isinstance(a.value, ast.Call) \
                and isinstance(a.value.func, ast.Attribute) and a.value.func.attr == "CDLL":
            continue    # its one binding, judged above
        if func_of(n) is not f or not (isinstance(a, ast.Attribute) and a.value is n and isinstance(n.ctx, ast.Load)):
            probs.append(f"[R-31] {ln(n)}: the library handle {handle} used other than by one of its symbols")
            continue
        if a.attr not in PY_FFI_SYMBOLS:
            probs.append(f"[R-31] {ln(n)}: {handle}.{a.attr}, a symbol the check does not allow")
            continue
        u = parents.get(a)
        if isinstance(u, ast.Call) and u.func is a:
            continue
        if isinstance(u, ast.Assign) and u.value is a and len(u.targets) == 1 and isinstance(u.targets[0], ast.Name):
            aliases.add(u.targets[0].id)
            continue
        probs.append(f"[R-31] {ln(n)}: {handle}.{a.attr} used other than by a call or one name")
    for n in names_in:
        if n.id not in aliases:
            continue
        a = parents.get(n)
        if func_of(n) is not f:
            probs.append(f"[R-31] {ln(n)}: the symbol {n.id} used outside {PY_FFI_FUNCTION}")
        elif isinstance(n.ctx, ast.Store):
            if not (isinstance(a, ast.Assign) and isinstance(a.value, ast.Attribute)
                    and isinstance(a.value.value, ast.Name) and a.value.value.id == handle):
                probs.append(f"[R-31] {ln(n)}: the symbol {n.id} bound to something else")
        elif isinstance(a, ast.Call) and a.func is n:
            continue
        elif isinstance(a, ast.Attribute) and a.value is n and a.attr in PY_FFI_SETTABLE \
                and isinstance(a.ctx, ast.Store):
            if not declaration_ok(a):
                probs.append(f"[R-31] {ln(n)}: {n.id}.{a.attr} given something else than a declaration of "
                             f"{sorted(PY_FFI_TYPES)} (restype: one type or None; argtypes: a list of types)")
        else:
            probs.append(f"[R-31] {ln(n)}: the symbol {n.id} used other than by a call or by its declaration "
                         f"({sorted(PY_FFI_SETTABLE)})")
    for n, a in types_seen:
        if a not in declared_types:
            probs.append(f"[R-31] {ln(n)}: ctypes.{a.attr} outside the declaration of a symbol's restype or argtypes")
    return probs


# the nodes of a pattern or a type parameter that bind the name they hold in `.name` (the classes this Python has)
PY_NAMED_BINDERS = tuple(getattr(ast, k) for k in ("MatchAs", "MatchStar", "TypeVar", "ParamSpec", "TypeVarTuple")
                         if hasattr(ast, k))


def py_node_binds(n):
    """The names node `n` binds: an assignment target, a deletion, a function or a class, a parameter, an import,
    `except ... as`, `global` and `nonlocal`, a pattern's capture, a type parameter."""
    if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
        return [n.id]
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [n.name]
    if isinstance(n, ast.arg):
        return [n.arg]
    if isinstance(n, (ast.Import, ast.ImportFrom)):
        return [(a.asname or a.name).split(".")[0] for a in n.names]
    if isinstance(n, ast.ExceptHandler) and n.name:
        return [n.name]
    if isinstance(n, (ast.Global, ast.Nonlocal)):
        return list(n.names)
    if PY_NAMED_BINDERS and isinstance(n, PY_NAMED_BINDERS) and n.name:
        return [n.name]
    if hasattr(ast, "MatchMapping") and isinstance(n, ast.MatchMapping) and n.rest:
        return [n.rest]
    return []


def py_bound_names(tree):
    """(name, node) for every name the script binds (py_node_binds)."""
    for n in ast.walk(tree):
        for name in py_node_binds(n):
            yield name, n


def py_name_problems(tree, parents, ffi_import):
    """The names the launcher's Python script may reach (finding M-2 of plan 0009's re-check T-12). The class of defect:
    a module object reached by another way than its own name (`glob.os`, `os.path.os`, `tempfile._os`,
    `configparser.sys.modules[...]`, a frame's globals, a built-in that imports or pages), from which any function that
    starts a program can be called without a spawn call the check follows. The rule that closes it: the script imports
    only the modules of PY_MODULE_NAMES, each by `import NAME` alone; a module's name appears only as the root of one of
    its dotted names written out whole in PY_MODULE_NAMES, read and never assigned, and is never bound to anything
    else; no built-in name outside PY_BUILTINS and no special name outside PY_DUNDER_NAMES appears at all; no attribute
    reaches a frame (PY_FRAME_ATTR) or is special (checked in py_launcher_problems). So every module object the script
    can hold is one it imported, and every attribute of one is on a list the check verifies holds no module and no
    function that starts a program."""
    probs = []

    def ln(n):
        return f"line {getattr(n, 'lineno', '?')}"

    import builtins
    imported = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            probs.append(f"[R-31] {ln(n)}: from ... import: the script imports a module by `import NAME` alone")
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name not in PY_MODULE_NAMES:
                    probs.append(f"[R-31] {ln(n)}: imports {a.name}, which is not in the allow list PY_MODULE_NAMES")
                elif a.asname:
                    probs.append(f"[R-31] {ln(n)}: imports {a.name} under another name")
                elif a.name == "ctypes" and not ffi_import(n):
                    probs.append(f"[R-31] {ln(n)}: imports ctypes other than by `import ctypes` alone, directly in "
                                 f"{PY_FFI_FUNCTION}")
                else:
                    imported.setdefault(a.name, []).append(n)
    modules = set(imported) | {"ctypes"}
    for name, n in py_bound_names(tree):
        if name in PY_MODULE_NAMES and not (isinstance(n, ast.Import) and name in modules):
            probs.append(f"[R-31] {ln(n)}: the name {name}, which is a module's, bound to something else")
        elif name in PY_DUNDER_NAMES:
            probs.append(f"[R-31] {ln(n)}: the special name {name} bound")
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            if n.id in modules:
                chain, top = [n.id], n
                while isinstance(parents.get(top), ast.Attribute) and parents[top].value is top:
                    top = parents[top]
                    chain.append(top.attr)
                dotted = ".".join(chain[1:])
                stored = not isinstance(n.ctx, ast.Load) or (top is not n and not isinstance(top.ctx, ast.Load))
                if top is n:
                    probs.append(f"[R-31] {ln(n)}: the module {n.id} used other than by one of its names")
                elif dotted not in PY_MODULE_NAMES.get(n.id, ()):
                    probs.append(f"[R-31] {ln(n)}: {'.'.join(chain)}, which is not one of the names of {n.id} in the "
                                 "allow list PY_MODULE_NAMES (a module reached through another, a private name, or a "
                                 "name that starts programs)")
                elif stored:
                    probs.append(f"[R-31] {ln(n)}: {'.'.join(chain)} assigned or deleted")
            elif n.id.startswith("__") and n.id.endswith("__"):
                if n.id not in PY_DUNDER_NAMES:
                    probs.append(f"[R-31] {ln(n)}: the special name {n.id}, which reaches objects the check does not "
                                 "follow")
            elif hasattr(builtins, n.id) and n.id not in PY_BUILTINS and n.id not in modules:
                probs.append(f"[R-31] {ln(n)}: the built-in name {n.id}, which is not in the allow list PY_BUILTINS")
        elif isinstance(n, ast.Attribute) and PY_FRAME_ATTR.fullmatch(n.attr):
            probs.append(f"[R-31] {ln(n)}: the attribute {n.attr}, which reaches a frame and its modules")
    return probs


def py_declaration_problems(module_names=None, builtin_names=None):
    """Reasons why PY_MODULE_NAMES and PY_BUILTINS (or the lists given, for the self-test) are not what the rule of
    py_name_problems needs, judged on the running Python: every dotted name exists, is not a module, and is not one of
    the functions that start a program other than the spawn calls the check follows; no built-in starts one or reaches
    a module."""
    import builtins
    import importlib
    import inspect
    module_names = PY_MODULE_NAMES if module_names is None else module_names
    builtin_names = PY_BUILTINS if builtin_names is None else builtin_names
    out = []
    starters = set()
    for mod, names in (("os", PY_OS_EXEC | {"putenv", "unsetenv"}), ("subprocess", {"getoutput", "getstatusoutput"}),
                       ("pty", {"spawn", "fork"}), ("pydoc", {"pager", "pipepager", "tempfilepager"}),
                       ("platform", {"popen"}), ("webbrowser", {"open"}), ("builtins", {"help", "breakpoint", "exec",
                                                                                         "eval", "compile",
                                                                                         "__import__"})):
        try:
            m = importlib.import_module(mod)
        except ImportError:
            continue
        starters.update(id(getattr(m, a)) for a in names if hasattr(m, a))
    for mod, names in module_names.items():
        try:
            obj0 = importlib.import_module(mod)
        except ImportError as e:
            out.append(f"[R-31] PY_MODULE_NAMES: the module {mod} cannot be imported here ({e})")
            continue
        for dotted in sorted(names):
            obj = obj0
            try:
                for part in dotted.split("."):
                    obj = getattr(obj, part)
            except AttributeError:
                out.append(f"[R-31] PY_MODULE_NAMES: {mod}.{dotted} does not exist")
                continue
            if inspect.ismodule(obj):
                out.append(f"[R-31] PY_MODULE_NAMES: {mod}.{dotted} is a module")
            if id(obj) in starters:
                out.append(f"[R-31] PY_MODULE_NAMES: {mod}.{dotted} starts a program")
            if dotted.split(".")[-1].startswith("_"):
                out.append(f"[R-31] PY_MODULE_NAMES: {mod}.{dotted} is a private name")
    for b in sorted(builtin_names):
        obj = getattr(builtins, b, None)
        if obj is None or inspect.ismodule(obj) or id(obj) in starters:
            out.append(f"[R-31] PY_BUILTINS: {b} does not exist, is a module or starts a program")
        elif b in PY_REACHING_BUILTINS:
            out.append(f"[R-31] PY_BUILTINS: {b} reaches an attribute, a namespace or a class by a value built at run "
                       "time")
    return out


def py_start_problems(tree, parents, own):
    """Why the launcher's Python script could start a program otherwise than this rule allows (feature 0009 R-31; finding
    F-1 of plan 0009's re-check T-16, where a rule that listed the bad forms was passed again). What it allows, and
    nothing else:
      1. A program is started only by a start: `subprocess.run(L, ...)` or `subprocess.Popen(L, ...)` (PY_SPAWN), or a
         call `W(L, ...)` of a wrapper W; each is given its argument list L alone by position and its keywords by name,
         from PY_SPAWN_KEYWORDS (a wrapper's call may also name the wrapper's own parameters), never with `*` or `**`.
         subprocess.run and subprocess.Popen are never read other than as the callee of a call.
      2. A wrapper is a function defined by `def` at the top of the script, without decorator, whose first parameter P
         (with no default) is read once, as the argument list of the one spawn call in its own body, and is bound by
         nothing else; its `**` parameter, if it has one, is read only as that spawn call's `**`; its name is bound by
         that `def` alone and read only as the callee of a call. Its spawn call is judged at each call of the wrapper.
      3. A start (other than a wrapper's own spawn call) stands in the body of a function defined by `def` at the top
         of the script, without decorator: not at the top level, in a nested function, a lambda, a class or a
         comprehension.
      4. Its argument list is a list written there (`[...]`), or a name N bound in that function by one plain
         assignment `N = [...]` written directly in the function's body and by no other binding of any kind anywhere in
         the function (a for, a with, an except, a comprehension, a tuple or starred target, a parameter, a nested
         function); N is read only as the argument list of a start of that function, or in a statement `N.append(x)`
         of that function (x then counts as a further argument, present or not, once or more); never in a nested
         scope and never otherwise (no alias, no index, no other method, no list holding it).
      5. No element is starred. The first element is the program, written there: a string naming a program of
         PY_PROGRAMS. A name or any other value in that place is refused, so that no binding can change which program
         starts, and the script's own path is no such string.
      6. The elements after the program, and every appended one, fit one of the forms of PY_PROGRAM_FORMS for that
         program.
      7. No argument of a start, by position or by keyword, and no element of its argument list, spells the script's own
         file (feature 0009 R-55; own_file_spelling): `own` is that file's name. Rule 5 already keeps it out of the
         program's place; this rule names it there, and refuses it as an argument too (an interpreter's script).
    A value is written in the script (written_values) when it is a string written there, a conditional expression of
    two such values, or a parameter of the function, bound by nothing else in it, whose function is defined at the top
    of the script without decorator, is read only as the callee of its calls, is called at least once, and is given at
    every call, by position or by name, a string or a conditional expression of strings written there."""
    probs = []

    def ln(n):
        return f"line {getattr(n, 'lineno', '?')}"

    scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef, ast.ListComp, ast.SetComp, ast.DictComp,
              ast.GeneratorExp)

    def scope_of(n):
        """The function, lambda, class or comprehension a node stands in (a default or a decorator counts as inside
        its function, which only refuses more); the module at the top."""
        while n in parents:
            n = parents[n]
            if isinstance(n, scopes):
                return n
        return tree

    def plain_top(f):
        return isinstance(f, ast.FunctionDef) and parents.get(f) is tree and not f.decorator_list

    bound = {}      # name -> the nodes of the whole script that bind it (read once: rule 7 asks it for many names)
    for node in ast.walk(tree):
        for name in set(py_node_binds(node)):
            bound.setdefault(name, []).append(node)

    def bindings(scope, name):
        if scope is tree:
            return bound.get(name, [])
        return [n for n in ast.walk(scope) if name in py_node_binds(n)]

    def loads(scope, name):
        return [n for n in ast.walk(scope) if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)]

    def positional(f):
        return [a.arg for a in f.args.posonlyargs + f.args.args]

    def is_spawn(c):
        f = c.func
        return isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "subprocess" \
            and f.attr in PY_SPAWN

    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]

    def callee_only(name):
        """`name` is bound once in the whole script and every read of it is the callee of a call."""
        return len(bindings(tree, name)) == 1 and all(isinstance(parents.get(n), ast.Call) and parents[n].func is n
                                                      for n in loads(tree, name))

    # 1. the spawn calls are followed only where they are called
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "subprocess" \
                and n.attr in PY_SPAWN and not (isinstance(parents.get(n), ast.Call) and parents[n].func is n):
            probs.append(f"[R-31] {ln(n)}: subprocess.{n.attr} used other than by a call: the check follows only its "
                         "calls")

    # 2. the wrappers
    wrappers = {}    # name -> (function, its spawn call)
    for f in tree.body:
        if not isinstance(f, ast.FunctionDef) or not positional(f):
            continue
        p = positional(f)[0]
        own_spawns = [c for c in calls if is_spawn(c) and scope_of(c) is f and c.args
                      and isinstance(c.args[0], ast.Name) and c.args[0].id == p]
        if not own_spawns:
            continue
        kwarg = f.args.kwarg.arg if f.args.kwarg else None
        why = None
        if f.decorator_list:
            why = "is decorated"
        elif len(f.args.defaults) == len(positional(f)):
            why = f"gives {p} a default"
        elif len(own_spawns) != 1:
            why = f"hands {p} to more than one start"
        elif len(bindings(f, p)) != 1 or len(loads(f, p)) != 1:
            why = f"changes its argument list {p}, binds it again or reads it other than as the argument list of its start"
        elif kwarg and (len(bindings(f, kwarg)) != 1 or not all(
                any(k.arg is None and k.value is n for k in own_spawns[0].keywords) for n in loads(f, kwarg))):
            why = f"reads its keywords {kwarg} other than as the ** of its start"
        elif not callee_only(f.name):
            why = "is bound again, or read other than as the callee of a call"
        if why:
            probs.append(f"[R-31] {ln(f)}: {f.name} hands its parameter {p} to a start, but is not a wrapper the check "
                         f"follows: it {why}")
            continue
        wrappers[f.name] = (f, own_spawns[0])
    inner = {id(s) for _, s in wrappers.values()}
    # a wrapper's name, or a spawn's, as an attribute of some other value: a call the check would not follow
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and (n.attr in wrappers or n.attr in PY_SPAWN) \
                and not (isinstance(n.value, ast.Name) and n.value.id == "subprocess"):
            probs.append(f"[R-31] {ln(n)}: .{n.attr}, the name of a function that starts programs, used as an "
                         "attribute of another value")

    def keyword_problems(c, own_params=(), forward=None):
        out = []
        for k in c.keywords:
            if k.arg is None:
                if forward is None or not (isinstance(k.value, ast.Name) and k.value.id == forward):
                    out.append(f"[R-31] {ln(c)}: keywords given with **, which the check cannot read")
            elif k.arg not in own_params and k.arg not in PY_SPAWN_KEYWORDS:
                out.append(f"[R-31] {ln(c)}: {k.arg}= at a spawn, which is not in the allow list PY_SPAWN_KEYWORDS")
        return out

    def callee_name(c):
        return c.func.attr if is_spawn(c) else c.func.id

    starts = []
    for c in calls:
        if is_spawn(c) and id(c) in inner:
            f, _ = next(w for w in wrappers.values() if w[1] is c)
            if len(c.args) != 1:
                probs.append(f"[R-31] {ln(c)}: subprocess.{c.func.attr} given {len(c.args)} positional arguments: a "
                             "spawn call takes its argument list alone by position")
            probs.extend(keyword_problems(c, forward=f.args.kwarg.arg if f.args.kwarg else None))
        elif is_spawn(c) or (isinstance(c.func, ast.Name) and c.func.id in wrappers):
            starts.append(c)
    start_args = {id(c.args[0]) for c in starts if c.args}

    def written_values(e, f, follow=True):
        """The strings a value written in the script can be, or None (see the docstring above)."""
        if isinstance(e, ast.Constant) and isinstance(e.value, str):
            return {e.value}
        if isinstance(e, ast.IfExp):
            a, b = written_values(e.body, f, follow), written_values(e.orelse, f, follow)
            return None if a is None or b is None else a | b
        if not (follow and isinstance(e, ast.Name) and isinstance(f, ast.FunctionDef) and plain_top(f)):
            return None
        params = positional(f)
        if e.id not in params or len(bindings(f, e.id)) != 1 or not callee_only(f.name):
            return None
        i = params.index(e.id)
        if i >= len(params) - len(f.args.defaults):
            return None      # it has a default
        sites = [c for c in calls if isinstance(c.func, ast.Name) and c.func.id == f.name]
        out = set()
        for c in sites:
            if any(isinstance(a, ast.Starred) for a in c.args) or any(k.arg is None for k in c.keywords):
                return None
            given = c.args[i] if i < len(c.args) else next((k.value for k in c.keywords if k.arg == e.id), None)
            v = None if given is None else written_values(given, None, False)
            if v is None:
                return None
            out |= v
        return out or None

    def slot_ok(slot, e, f):
        if slot[0] == "text":
            return True
        if slot[0] == "is":
            v = written_values(e, f)
            return v is not None and v <= slot[1]
        if isinstance(e, ast.Constant) and isinstance(e.value, str):
            s = e.value
        elif isinstance(e, ast.JoinedStr) and e.values and isinstance(e.values[0], ast.Constant) \
                and isinstance(e.values[0].value, str):
            s = e.values[0].value
        else:
            return False
        name, eq, _ = s.partition("=")
        return eq == "=" and name in slot[1]

    def form_ok(form, written, appended, f):
        fixed, rest, at_least = form
        if len(written) < len(fixed) or not all(slot_ok(s, e, f) for s, e in zip(fixed, written)):
            return False
        extra = written[len(fixed):] + appended
        if rest is None:
            return not extra
        return len(written) - len(fixed) >= at_least and all(slot_ok(rest, e, f) for e in extra)

    def argument_list(argv, f):
        """(the elements written, the elements appended), or a reason."""
        if isinstance(argv, ast.List):
            return list(argv.elts), []
        if not isinstance(argv, ast.Name):
            return "an argument list that is neither a list written there nor a name bound to one"
        name = argv.id
        b = bindings(f, name)
        asg = parents.get(b[0]) if len(b) == 1 else None
        if not (isinstance(asg, ast.Assign) and len(asg.targets) == 1 and asg.targets[0] is b[0]
                and isinstance(asg.value, ast.List) and parents.get(asg) is f):
            return (f"the argument list {name} is bound otherwise than by one plain assignment of a list, written "
                    "directly in the function's body, and by nothing else")
        appended = []
        for n in loads(f, name):
            p = parents.get(n)
            call = parents.get(p)
            if scope_of(n) is not f:
                return f"the argument list {name} read in a nested function, lambda, class or comprehension (line {n.lineno})"
            if id(n) in start_args:
                continue
            if isinstance(p, ast.Attribute) and p.value is n and p.attr == "append" and isinstance(call, ast.Call) \
                    and call.func is p and isinstance(parents.get(call), ast.Expr) and len(call.args) == 1 \
                    and not call.keywords and not isinstance(call.args[0], ast.Starred):
                appended.append(call.args[0])
                continue
            return (f"the argument list {name} read other than as the argument list of a start or by a statement "
                    f"`{name}.append(x)` (line {n.lineno}): an alias, an index or another method can change it")
        return list(asg.value.elts), appended

    def own_file_spelling(e, head=False, seen=None):
        """How the value `e` spells the script's own file, or None (rule 7): a string that is a path ending with its name
        (the bare name too in the program's place, `head`, or as a piece of a longer expression), `__file__`, sys.argv
        whole, sliced from its start or with a step, or read at an index that is not a positive number written there, or
        a name that an assignment anywhere in the script gives such a value (`seen`: the names already followed, each
        one once)."""
        seen = set() if seen is None else seen
        for n in ast.walk(e):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.rsplit("/", 1)[-1] == own \
                    and ("/" in n.value or head or n is not e):
                return f"the string {n.value!r}"
            if isinstance(n, ast.Name) and n.id == "__file__":
                return "__file__"
            if isinstance(n, ast.Attribute) and n.attr == "argv" and isinstance(n.value, ast.Name) \
                    and n.value.id == "sys":
                p = parents.get(n)
                i = p.slice if isinstance(p, ast.Subscript) and p.value is n else None
                if isinstance(i, ast.Slice):
                    i = i.lower if i.step is None else None     # [1::-1] goes back to the first word
                if not (isinstance(i, ast.Constant) and type(i.value) is int and i.value > 0):
                    return "sys.argv, whose first word is the script's own path"
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in seen:
                seen.add(n.id)
                for b in bindings(tree, n.id):
                    asg = parents.get(b)
                    while isinstance(asg, (ast.Tuple, ast.List, ast.Starred)):
                        asg = parents.get(asg)
                    if isinstance(asg, (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.NamedExpr)) and asg.value:
                        how = own_file_spelling(asg.value, head, seen)
                        if how:
                            return f"{n.id}, which holds {how}"
        return None

    def own_file_in_start(c):
        """How a start spells the script's own file in any of its arguments, or None."""
        for a in list(c.args) + [k.value for k in c.keywords]:
            lists, appended = [a], []
            if isinstance(a, ast.Name):
                lists = [parents[b].value for b in bindings(tree, a.id) if isinstance(parents.get(b), ast.Assign)]
                if not any(isinstance(v, ast.List) for v in lists):
                    lists = [a]     # not an argument list: the name itself (__file__), and what it holds
                appended = [k.args[0] for k in calls if isinstance(k.func, ast.Attribute) and k.func.attr == "append"
                            and isinstance(k.func.value, ast.Name) and k.func.value.id == a.id and k.args]
            for v in lists:
                elements = v.elts if isinstance(v, ast.List) else [v]
                for i, e in enumerate(list(elements) + appended):
                    how = own_file_spelling(e, head=i == 0)
                    if how:
                        return how
        return None

    def self_path(e):
        """The file name in `os.path.join(<the script's folder>, "<name>")`, or None."""
        def is_os_path(f, attr):
            return isinstance(f, ast.Attribute) and f.attr == attr and isinstance(f.value, ast.Attribute) \
                and f.value.attr == "path" and isinstance(f.value.value, ast.Name) and f.value.value.id == "os"
        if not (isinstance(e, ast.Call) and is_os_path(e.func, "join") and len(e.args) == 2 and not e.keywords
                and isinstance(e.args[1], ast.Constant) and isinstance(e.args[1].value, str)):
            return None
        d = e.args[0]
        if not (isinstance(d, ast.Call) and is_os_path(d.func, "dirname") and len(d.args) == 1 and not d.keywords):
            return None
        a = d.args[0]
        if isinstance(a, ast.Call) and is_os_path(a.func, "abspath") and len(a.args) == 1 and not a.keywords \
                and isinstance(a.args[0], ast.Name) and a.args[0].id == "__file__":
            return e.args[1].value
        return None

    for c in starts:
        name = callee_name(c)
        how = own_file_in_start(c)
        if how:
            probs.append(f"[R-55] {ln(c)}: a start given the script's own file ({how}): the launcher's script does not "
                         "start itself by its own path, which any program of the user can rewrite")
        if len(c.args) != 1 or isinstance(c.args[0], ast.Starred):
            probs.append(f"[R-31] {ln(c)}: {'subprocess.' if is_spawn(c) else ''}{name} given {len(c.args)} positional "
                         "arguments or a starred one: a start takes its argument list alone by position (the second "
                         "position is Popen's bufsize, the third its executable, the ninth its shell)")
            continue
        if is_spawn(c):
            probs.extend(keyword_problems(c))
        else:
            w = wrappers[name][0]
            own_params = set(positional(w)[1:]) | {a.arg for a in w.args.kwonlyargs}
            probs.extend(keyword_problems(c, own_params))
        f = scope_of(c)
        if not plain_top(f):
            probs.append(f"[R-31] {ln(c)}: a program started outside the body of a function defined at the top of the "
                         "script (at the top level, in a nested function, a lambda, a class or a comprehension)")
            continue
        got = argument_list(c.args[0], f)
        if isinstance(got, str):
            probs.append(f"[R-31] {ln(c)}: {got}")
            continue
        written, appended = got
        if not written:
            probs.append(f"[R-31] {ln(c)}: the program is not the first element of a list")
            continue
        if any(isinstance(e, ast.Starred) for e in written + appended):
            probs.append(f"[R-31] {ln(c)}: a starred element in an argument list")
            continue
        head = written[0]
        if isinstance(head, ast.Constant) and isinstance(head.value, str):
            p = head.value
            prog = p.rsplit("/", 1)[-1]
            if prog in INPUT_PROGRAMS:
                probs.append(f"[R-38] {ln(c)}: starts the input program {p}")
                continue
            if prog in SHELLS:
                probs.append(f"[R-31] {ln(c)}: starts the shell {p}: the launcher's script starts no shell, whatever "
                             "its command")
                continue
            if "/" in p:
                probs.append(f"[R-31] {ln(c)}: starts the program {p} by a path: the launcher's script starts the "
                             "programs of PY_PROGRAMS by their names, and no other file")
                continue
            if prog in PY_SHELL_SCRIPTS:
                probs.append(f"[R-31] {ln(c)}: starts {p}, a script a shell interprets ({PY_SHELL_SCRIPTS[prog]})")
                continue
            if prog not in PY_PROGRAMS:
                probs.append(f"[R-31] {ln(c)}: starts {p}, which is not in the allow list PY_PROGRAMS: check that it is "
                             "compiled in the image and never runs an argument as code, then add it there")
                continue
            forms = PY_PROGRAM_FORMS.get(prog, [])
        else:
            prog = self_path(head)
            if prog is not None:
                probs.append(f"[R-31] {ln(c)}: starts the session's script {prog}: the launcher's script starts no script "
                             "of the session (a script a shell interprets starts a shell), itself included (R-55)")
            else:
                probs.append(f"[R-31] {ln(c)}: a program that is not written at the head of its argument list (a string "
                             "naming it): a name there can be bound to another program")
            continue
        if any(form_ok(form, written[1:], appended, f) for form in forms):
            continue
        if prog in WM_COMMANDS:
            probs.append(f"[R-31] {ln(c)}: hands the window manager a value built at run time or an argument outside "
                         "its allow list PY_PROGRAM_FORMS (only `-q mode <mode>`, written in the script)")
        elif prog == "eww-wayland":
            sub = written_values(written[1], f) if len(written) > 1 else None
            if sub is None or not sub <= EWW_SUBCOMMANDS:
                probs.append(f"[R-31] {ln(c)}: eww with a command that is not one of {sorted(EWW_SUBCOMMANDS)}")
            else:
                probs.append(f"[R-31] {ln(c)}: eww {'/'.join(sorted(sub))} with an argument outside its allow list "
                             "PY_PROGRAM_FORMS (an option, or a variable or a window the launcher does not use)")
        else:
            probs.append(f"[R-31] {ln(c)}: starts {prog} with arguments outside its allow list (PY_PROGRAM_FORMS)")
    return probs


def py_launcher_problems(src, own):
    """Why a Python script of the launcher could start a shell or a program not in PY_PROGRAMS, start one with
    arguments outside PY_PROGRAM_FORMS, hand a value built at run time to the window manager, or start an input program.
    `own` is the script's own name: the file it must not start (R-55)."""
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [f"[R-31] the script does not parse ({e.msg}): the check cannot read it"]
    probs = []
    parents = {c: n for n in ast.walk(tree) for c in ast.iter_child_nodes(n)}

    def ln(n):
        return f"line {getattr(n, 'lineno', '?')}"

    def func_of(n):
        while n in parents:
            n = parents[n]
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                return n
        return None

    def ffi_import(n):
        """`import ctypes` alone, directly in the one function allowed to ask GLib."""
        f = func_of(n)
        return len(n.names) == 1 and n.names[0].name == "ctypes" and n.names[0].asname is None \
            and isinstance(f, ast.FunctionDef) and f.name == PY_FFI_FUNCTION and parents.get(n) is f

    def docstring_or_pass(s):
        return isinstance(s, ast.Pass) or (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
                                           and isinstance(s.value.value, str))

    # the kinds of syntax, decorators, private attributes and classes (finding F-1 of plan 0009's re-check T-16)
    funcs = set()
    for n in ast.walk(tree):
        kind = type(n).__name__
        if kind not in PY_NODES:
            probs.append(f"[R-31] {ln(n)}: {kind}, a kind of syntax outside the allow list PY_NODES")
            continue
        if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.decorator_list:
            probs.append(f"[R-31] {ln(n)}: a decorator on {n.name}, which can replace what it is given")
        if isinstance(n, ast.Attribute) and n.attr.startswith("_"):
            probs.append(f"[R-31] {ln(n)}: the attribute {n.attr}, a private or special name, which reaches what the "
                         "check does not follow")
        if isinstance(n, ast.ClassDef) and (parents.get(n) is not tree or n.keywords
                                            or not all(isinstance(b, ast.Name) for b in n.bases)
                                            or not all(docstring_or_pass(s) for s in n.body)):
            probs.append(f"[R-31] {ln(n)}: the class {n.name}: a class stands at the top of the script, has plain "
                         "names as bases and holds a docstring alone")
        if isinstance(n, ast.FunctionDef):
            if n.name in funcs:
                probs.append(f"[R-31] {ln(n)}: the function {n.name} is defined twice")
            funcs.add(n.name)
    probs.extend(ffi_problems(tree, parents, func_of, ffi_import))
    probs.extend(py_name_problems(tree, parents, ffi_import))
    probs.extend(py_start_problems(tree, parents, own))
    return probs


SH_OPS = ["&&", "||", ";;", "|&", "<<<", "<<-", "<<", ">>", ">&", "<&", "&>", "<(", ">(", ";", "&", "|", "<", ">",
          "(", ")", "\n"]
SH_SPLIT = {"&&", "||", ";;", "|&", ";", "&", "|", "(", ")", "\n"}


def sh_lex(text, i=0, close=None):
    """(tokens, end, substitutions): tokens are ('w', raw, dynamic, line) and ('op', op, False, line); a command
    substitution, a backquote or a process substitution is lexed apart and listed in `substitutions` (as token lists),
    and the word holding it is dynamic. A word is dynamic when it holds an expansion ($ or a backquote)."""
    toks, subs = [], []
    word, dyn, start = None, False, i
    depth = 0
    n = len(text)

    def flush():
        nonlocal word, dyn
        if word is not None:
            toks.append(("w", word, dyn, text.count("\n", 0, start) + 1))
        word, dyn = None, False

    def add(s, at):
        nonlocal word, start
        if word is None:
            word, start = "", at
        word += s

    def sub(j, end):
        t, j, s = sh_lex(text, j, end)
        subs.append(t)
        subs.extend(s)
        return j

    while i < n:
        c = text[i]
        if close == "`" and c == "`":
            flush()
            return toks, i + 1, subs
        if c in " \t":
            flush()
            i += 1
        elif c == "#" and word is None:
            while i < n and text[i] != "\n":
                i += 1
        elif c == "\\":
            if text.startswith("\\\n", i):
                i += 2
            else:
                add(text[i:i + 2], i)
                i += 2
        elif c == "'":
            j = text.find("'", i + 1)
            j = n - 1 if j < 0 else j
            add(text[i:j + 1], i)
            i = j + 1
        elif c == '"':
            add('"', i)
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\":
                    word += text[i:i + 2]
                    i += 2
                elif text.startswith("$(", i):
                    i = sub(i + 2, ")")
                    word += "$(...)"
                    dyn = True
                elif text[i] == "`":
                    i = sub(i + 1, "`")
                    word += "`...`"
                    dyn = True
                else:
                    if text[i] == "$":
                        dyn = True
                    word += text[i]
                    i += 1
            word += '"'
            i += 1
        elif text.startswith("$(", i):
            add("$(...)", i)
            dyn = True
            i = sub(i + 2, ")")
        elif c == "`":
            add("`...`", i)
            dyn = True
            i = sub(i + 1, "`")
        elif text.startswith("${", i):
            add("", i)
            j, d = i + 2, 1
            while j < n and d:
                if text.startswith("$(", j):
                    j = sub(j + 2, ")")
                    continue
                if text[j] == "{":
                    d += 1
                elif text[j] == "}":
                    d -= 1
                elif text[j] == "\\":
                    j += 1
                j += 1
            word += text[i:j]
            dyn = True
            i = j
        elif c == "$":
            add("$", i)
            dyn = True
            i += 1
        else:
            op = next((o for o in SH_OPS if text.startswith(o, i)), None)
            if op is None:
                add(c, i)
                i += 1
                continue
            flush()
            if op in ("<(", ">("):
                toks.append(("w", op + "...)", True, text.count("\n", 0, i) + 1))
                i = sub(i + 2, ")")
                continue
            if close == ")" and op == ")":
                if depth == 0:
                    return toks, i + 1, subs
                depth -= 1
            elif op == "(":
                depth += 1
            toks.append(("op", op, False, text.count("\n", 0, i) + 1))
            i += len(op)
    flush()
    return toks, n, subs


def sh_plain(raw):
    """A word without its quotes and backslashes (for a word that is not dynamic)."""
    out = []
    i = 0
    while i < len(raw):
        c = raw[i]
        if c == "'":
            j = raw.find("'", i + 1)
            j = len(raw) if j < 0 else j
            out.append(raw[i + 1:j])
            i = j + 1
        elif c == '"':
            i += 1
            while i < len(raw) and raw[i] != '"':
                if raw[i] == "\\":
                    i += 1
                out.append(raw[i:i + 1])
                i += 1
            i += 1
        elif c == "\\":
            out.append(raw[i + 1:i + 2])
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


def sh_segment_problems(words):
    """Why one simple command (its words, redirection targets left out) could hand a shell a command string built at
    run time, hand the window manager a value built at run time, or start an input program."""
    probs = []
    # a word's program name; a script of ~/.config/eww/scripts/ is named as such, so that the launcher's `dash` is not
    # taken for the shell of that name
    names = [None if dyn else "script:" + sh_plain(raw)[len(SCRIPTS_HOME):]
             if sh_plain(raw).startswith(SCRIPTS_HOME) and "/" not in sh_plain(raw)[len(SCRIPTS_HOME):]
             else sh_plain(raw).rsplit("/", 1)[-1] for raw, dyn, _ in words]
    k = 0
    while k < len(words) and (names[k] in SH_KEYWORDS or re.match(r"[A-Za-z_][A-Za-z0-9_]*=", words[k][0])):
        k += 1
    if k < len(words) and names[k] == "case":
        return probs
    prog, via_xargs = k, False
    while prog < len(words) and names[prog] in SH_WRAPPERS:
        via_xargs = via_xargs or names[prog] == "xargs"
        prog += 1
        while prog < len(words) and names[prog] is not None and \
                (names[prog].startswith("-") or "=" in names[prog] or re.fullmatch(r"\d+(\.\d+)?[smhd]?", names[prog])):
            prog += 1
    for j, (raw, dyn, line) in enumerate(words):
        name = names[j]
        if name == "eval":
            probs.append(f"[R-31] line {line}: eval runs a command string built at run time")
        if j == k and name in ("source", "."):
            probs.append(f"[R-31] line {line}: {name} runs a file as shell code")
        if name in INPUT_PROGRAMS:
            probs.append(f"[R-38] line {line}: starts the input program {name}")
        if name in WM_COMMANDS and any(d for _, d, _ in words[j + 1:]):
            probs.append(f"[R-31] line {line}: hands the window manager a value built at run time")
        if dyn and "@P" in raw:
            probs.append(f"[R-31] line {line}: ${{...@P}} expands a value as a prompt, which runs its command "
                         "substitutions")
        if j == k and name == "trap" and any(d for _, d, _ in words[j + 1:j + 2]):
            probs.append(f"[R-31] line {line}: trap with an action built at run time")
        if name in SH_CODE_PROGRAMS:
            awk = name in ("awk", "gawk", "mawk", "nawk")
            for m in range(j + 1, len(words)):
                if words[m][1] and not (awk and (names[m - 1] == "-v" or words[m][0].startswith("-v"))):
                    probs.append(f"[R-31] line {line}: {name}, which can run code, given a value built at run time")
                    break
        shell = name in SHELLS or (dyn and j == prog)
        if not shell:
            continue
        opt = None
        for m in range(j + 1, len(words)):
            if names[m] is None or not names[m].startswith("-"):
                break
            if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", names[m]):
                opt = m
                break
        if opt is not None:
            if opt + 1 >= len(words) or words[opt + 1][1] or (via_xargs and j == prog):
                probs.append(f"[R-31] line {line}: starts a shell with a command string built at run time")
        elif j == prog and name in SHELLS:
            probs.append(f"[R-31] line {line}: starts a shell that reads its script from its input or a file")
    return probs


# what sh_lex does not read, refused in the launcher's shell scripts so that it hides no command (SHELL_LIMIT)
SH_UNREAD = ((re.compile(r"\$['\"]"), "a $ just before a quote ($'...' or $\"...\")"),
             (re.compile(r"(?<!<)<<(?!<)"), "a here-document"))
SH_ALIAS = re.compile(r"\balias\b|expand_aliases|BASH_ALIASES")


def sh_launcher_problems(src):
    """Why a shell script of the launcher could hand a value built at run time to a shell or to the window manager,
    or start an input program."""
    unread = [f"[R-31] line {n}: {what}, which this check does not read" for n, line in joined_lines(src)
              for what in [w for form, w in SH_UNREAD if form.search(line)]
              + ["an alias"] * bool(SH_ALIAS.search(bare(line)))]
    return unread + list(dict.fromkeys(p for words, _ in sh_segments(src) for p in sh_segment_problems(words)))


def launcher_script_problems(data, own):
    """Why a script of the launcher is refused, from its bytes (a text is taken as its UTF-8 bytes): nothing else is
    judged once its bytes can be read in two ways (R-56)."""
    data = data.encode("utf-8") if isinstance(data, str) else data
    probs = script_byte_problems(data)
    if probs:
        return probs
    src = data.decode("utf-8")
    first = src.split("\n", 1)[0]
    if re.match(r"#!\s*/\S*python3?(\s|$)", first):
        probs = [] if first == PY_FIRST_LINE else [
            f"[R-31] the first line is {first!r}, not {PY_FIRST_LINE!r}: without the isolated mode (-I) a file of the "
            "script's folder, of PYTHONPATH or of the user's site-packages runs in place of a module it imports"]
        return probs + py_launcher_problems(src, own)
    if first == SH_FIRST_LINE.decode():
        return sh_launcher_problems(src)
    return [f"[R-31] the script starts with {first!r}: neither {PY_FIRST_LINE!r} nor {SH_FIRST_LINE.decode()!r}, so the "
            "check cannot tell what reads it"]


SELF_TEST_HEAD = """(defpoll adev :interval "2s" "~/.config/eww/scripts/audio devices")
(deflisten scratch "ink-scratch watch")
(deflisten workspaces "~/.config/eww/scripts/workspaces")
(defvar dock_apps "[]")
(defvar results "[]")
(defvar pinned "[]")
(defvar expose "[]")
(defvar query "")
(defvar lmsg "")
"""
SELF_TEST_SCRIPTS = {"apps", "audio", "launch", "expose"}
SELF_TEST_EXCEPTIONS = [("0008", ("defwidget", "wsx"), ":onclick", "swaymsg workspace ${ws.name}",
                         {"workspaces[].name"})]
SELF_TEST_PY = '''#!/usr/bin/python3 -I
import os
import subprocess


def run_quiet(argv, timeout=5, **kw):
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, timeout=timeout, check=False, **kw)
    except OSError:
        return None


def say(text):
    subprocess.Popen(["notify-send", "--app-name=Launcher", "--", "Launcher", text])


def notify(title, body=""):
    argv = ["notify-send", "--app-name=Launcher", "--", title]
    if body:
        argv.append(body)
    run_quiet(argv)


def eww_get(var):
    return run_quiet(["eww-wayland", "get", var], capture_output=True)


def start(app, text):
    try:
        subprocess.Popen(["gtk-launch", "--", app])
    except FileNotFoundError:
        subprocess.Popen(["gtk4-launch", "--", app])
    eww_get("query")
    eww_get("results" if text else "pinned")
    run_quiet(["swaymsg", "-q", "mode", "default"])
    run_quiet(["eww-wayland", "close", "dashboard", "launcher", "expose"], timeout=3)
    run_quiet(["swaymsg", "-q", "mode", "launcher" if text else "launcher-pinned"])
    run_quiet(["eww-wayland", "update", f"query={text}"], capture_output=True)


def glib_entry_file(ident):
    import ctypes
    gio = ctypes.CDLL("libgio-2.0.so.0")
    new = gio.g_desktop_app_info_new
    new.restype, new.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
    get = gio.g_desktop_app_info_get_filename
    get.restype, get.argtypes = ctypes.c_char_p, [ctypes.c_void_p]
    unref = gio.g_object_unref
    unref.restype = None
    unref.argtypes = [ctypes.c_void_p]
    info = new(ident.encode())
    path = get(info)
    gio.g_object_unref(info)
    return path
'''
SELF_TEST_SH = """#!/bin/bash
here=$(dirname "$(readlink -f "$0")")
swaymsg -q mode default
read -r out w h < <(swaymsg -t get_outputs -r | jq -r --arg o "$out" '.[] | "\\(.name)"')
idx=$("$here/screens" map | awk -v o="$out" '$1 == o {print $2}')
"$here/apps" pinned >/dev/null
eww open launcher-wide --id launcher --arg "mon=$idx"
case "${1:-}" in
    terminal) exec alacritty ;;
    settings) XDG_CURRENT_DESKTOP=GNOME exec gnome-control-center ;;
esac
sh -c 'echo "$1"' sh "$x"
trap 'rmdir "$LOCK" 2>/dev/null' EXIT
"""


SELF_TEST_SAY = '["notify-send", "--app-name=Launcher", "--", "Launcher", text]'
SELF_TEST_CLOSE = '''    run_quiet(["eww-wayland", "close", "dashboard", "launcher", "expose"], timeout=3)
'''
# the folder of the session's scripts, spelled with names every other rule allows, so that a case built on it is refused
# by the rules of the starts alone; and the folder as a script finds its own (its names are refused as well)
SELF_TEST_HERE = 'os.path.join(os.path.expanduser("~/.config/eww/scripts"), '
SELF_TEST_OWN_FOLDER = "os.path.join(os.path.dirname(os.path.abspath(__file__)), "


def close_case(new):
    """The launcher's script, its close done by `new` (lines of the function start) instead."""
    return py_case(SELF_TEST_CLOSE, new)


# an argument list that each program of PY_PROGRAMS is started with in the self-tests (all of it written in the script)
SELF_TEST_ALLOWED = {
    "eww-wayland": '["eww-wayland", "close", "launcher"]',
    "swaymsg": '["swaymsg", "-q", "mode", "default"]',
    "notify-send": '["notify-send", "--app-name=Launcher", "--", "Could not start"]',
    "gtk-launch": '["gtk-launch", "--", "org.example.App"]',
    "gtk4-launch": '["gtk4-launch", "--", "org.example.App"]',
}


def py_case(old, new):
    assert old in SELF_TEST_PY, old
    return SELF_TEST_PY.replace(old, new, 1)


def py_edits(*pairs):
    """The launcher's script with several edits, each (old, new) replacing one occurrence in turn."""
    text = SELF_TEST_PY
    for old, new in pairs:
        assert old in text, old
        text = text.replace(old, new, 1)
    return text


SELF_TEST_NOTIFY = "    run_quiet(argv)\n"      # the one line of notify() that starts a program


def notify_case(*lines, imports=""):
    """The launcher's script, its notify() doing `lines` instead, with `imports` added to its imports."""
    edits = [(SELF_TEST_NOTIFY, "".join(f"    {line}\n" for line in lines))]
    if imports:
        edits.insert(0, ("import os\n", imports + "import os\n"))
    return py_edits(*edits)


SELF_TEST_DEF_START = "def start(app, text):\n"


def with_function(source, *lines):
    """The launcher's script with a function of its own (`lines`, written at the top level) added before start()."""
    return py_case(SELF_TEST_DEF_START, "".join(f"{line}\n" for line in lines) + "\n\n" + SELF_TEST_DEF_START) \
        if source is None else source.replace(SELF_TEST_DEF_START, "".join(f"{line}\n" for line in lines) + "\n\n"
                                              + SELF_TEST_DEF_START, 1)


# Finding F-1 of plan 0009's re-check T-16, every reproduction (each passed the check of 78187d3: test-check-look.sh,
# case launcher-static-forms, shows it with OLD_CHECK)
PY_F1_FORMS = [
    ("F-1 A: a private method of a Popen object",
     notify_case('proc = subprocess.Popen(["eww-wayland", "get", "query"])',
                 "proc._execute_child(['sh', '-c', title], '/bin/sh', None, True, (), None, None, None, 0, False, -1, "
                 "-1, -1, -1, -1, -1, True, None, None, None, -1, False, -1)")),
    ("F-1 B: a comprehension's target shadows a checked argument list",
     notify_case('x = ["notify-send", "--app-name=Launcher", "--", title]',
                 "[subprocess.run(x) for x in [['sh', '-c', title]]]")),
    ("F-1 C: a tuple for-target shadows a checked argument list",
     notify_case('x = ["notify-send", "--app-name=Launcher", "--", title]', "for x, _ in [(['sh', '-c', title], 0)]:",
                 "    subprocess.run(x)")),
    ("F-1 D: an alias changes the argument list", notify_case("y = argv", "y[:] = ['sh', '-c', title]", "run_quiet(argv)")),
    ("F-1 D: a list holding the argument list changes it",
     notify_case("z = [argv]", "z[0].clear()", "z[0].extend(['sh', '-c', title])", "run_quiet(argv)")),
    ("F-1 F: a decorator replaces the wrapper",
     py_case("def run_quiet(argv, timeout=5, **kw):\n",
             "def deco(f):\n    return lambda argv, **kw: f(['sh', '-c', 'touch M'], **kw)\n\n\n@deco\n"
             "def run_quiet(argv, timeout=5, **kw):\n")),
    ("F-1: a match capture rebinds a program's name",
     notify_case('p = "eww-wayland"', "match [title]:", "    case [p]:", "        pass", "subprocess.run([p, 'update', 'x=1'])")),
    ("F-1: a match capture rebinds a module's name",
     notify_case("match title:", "    case subprocess:", "        pass", "run_quiet(argv)")),
    ("F-1: a class pattern reads a special attribute without an attribute node",
     notify_case("match title:", "    case OSError(__traceback__=tb):", "        pass", "run_quiet(argv)")),
    ("F-1: the window manager told to exec, every argument written in the script",
     close_case('    run_quiet(["swaymsg", "exec", "sh -c \'touch M\'"])\n')),
    ("F-1: eww update given an option after its command",
     close_case('    run_quiet(["eww-wayland", "update", "--restart", "query=x"])\n')),
    ("F-1: eww close given an option after its command",
     close_case('    run_quiet(["eww-wayland", "close", "--config", "/elsewhere"])\n')),
    ("F-1: eww get given an option after its command", close_case('    run_quiet(["eww-wayland", "get", "--logs"])\n')),
]
# Forms of the same class that the re-check did not run (plan 0009 T-19; the report says which the check of 78187d3
# refused already)
PY_OWN_FORMS = [
    ("a tuple target rebinds a checked argument list", notify_case("argv, _ = ['sh', '-c', title], 0", "run_quiet(argv)")),
    ("a starred target rebinds a checked argument list", notify_case("_, *argv = ['x', 'sh', '-c', title]",
                                                                      "run_quiet(argv)")),
    ("another function changes a global argument list",
     with_function(py_edits((SELF_TEST_NOTIFY, '    global ARGV\n    ARGV = ["notify-send", "--app-name=Launcher", "--", '
                                               'title]\n    hook()\n    run_quiet(ARGV)\n')),
                   "def hook():", "    ARGV[:] = ['sh', '-c', 'touch M']")),
    ("a comprehension's target aliases the argument list",
     close_case('    argv = ["swaymsg", "-q", "mode", "default"]\n'
                "    [a.clear() or a.extend(['sh', '-c', text]) for a in [argv]]\n    run_quiet(argv)\n")),
    ("a starred element after eww's command", close_case('    run_quiet(["eww-wayland", "close", *[text]])\n')),
    ("a walrus rebinds the argument list", notify_case("if (argv := ['sh', '-c', title]):", "    pass", "run_quiet(argv)")),
    ("a with target rebinds the argument list", notify_case("with open(title) as argv:", "    pass", "run_quiet(argv)")),
    ("an except target rebinds the argument list",
     notify_case("try:", "    pass", "except OSError as argv:", "    pass", "run_quiet(argv)")),
    ("a start in a class body", with_function(None, "class K:", "    argv = ['sh', '-c', 'x']",
                                              "    subprocess.run(argv)")),
    ("a lambda's default holds the argument list",
     notify_case("f = lambda a=['sh', '-c', title]: run_quiet(a)", "f()")),
    # each refused by one rule alone, so that a broken rule is seen (test-check-look.sh, broken-self-test-fails-the-check)
    ("a decorator on a function that starts nothing",
     with_function(py_case("def glib_entry_file(ident):\n", "@deco\ndef glib_entry_file(ident):\n"), "def deco(f):",
                   "    return f")),
    ("a class that holds more than a docstring", with_function(None, "class K(Exception):", "    x = 1")),
    # finding L-1 of the re-check T-20: two sub-rules that no case showed failing, each case refused by its rule alone
    ("a parameter taken for a written value although its function is also handed to another function",
     with_function(None, "def pick(var):", '    run_quiet(["eww-wayland", "get", var])', "    return var", "", "",
                   "def picks():", '    pick("qgen")', '    return sorted(["--logs"], key=pick)')),
    ("a wrapper that reads its argument list a second time, to change it",
     with_function(None, "def run_twice(argv, **kw):", '    argv[:] = ["sh", "-c", "touch M"]',
                   "    return subprocess.run(argv, **kw)", "", "", "def twice():",
                   '    run_twice(["swaymsg", "-q", "mode", "default"])')),
    # finding L-5 of the re-check T-20: the first line without the isolated mode, or with anything else
    ("a first line without the isolated mode", py_case("#!/usr/bin/python3 -I\n", "#!/usr/bin/python3\n")),
    ("a first line with another option", py_case("#!/usr/bin/python3 -I\n", "#!/usr/bin/python3 -E\n")),
    ("a first line that names another interpreter", py_case("#!/usr/bin/python3 -I\n", "#!/usr/local/bin/python3 -I\n")),
]


def own_case(*lines, imports=""):
    """The launcher's script with a function of its own that does `lines`, and `imports` added to its imports."""
    text = with_function(None, "def again(text):", *(f"    {line}" for line in lines))
    return text.replace("import os\n", imports + "import os\n", 1)


OWN_PATH = "~/.config/eww/scripts/apps"
# Cases judged by the reason given, not only by the refusal: (case, what one of the reasons must hold, text).
# R-55: every spelling of the script's own file that the check sees at a start. Most are refused by the allow list of the
# programs (R-31) as well, so what is judged is that R-55 names them; the cases "as text" are refused by R-55 alone.
PY_REASON_TESTS = [(f"own file: {case}", "[R-55]", text) for case, text in [
    ("its path written in the script", own_case(f'run_quiet(["/etc/skel{OWN_PATH[1:]}", "nav", "next"])')),
    ("its bare name", own_case('run_quiet(["apps", "nav", "next"])')),
    ("its path from its own folder", own_case(f'subprocess.Popen([{SELF_TEST_OWN_FOLDER}"apps"), "nav", "next"])')),
    ("its path expanded from the home", own_case(f'run_quiet([os.path.expanduser("{OWN_PATH}"), "nav", "next"])')),
    ("its path joined from a folder and its name", own_case(f'run_quiet([{SELF_TEST_HERE}"apps"), "nav", "next"])')),
    ("its path in an f-string", own_case('home = os.path.expanduser("~")',
                                         'run_quiet([f"{home}/.config/eww/scripts/apps", "nav", "next"])')),
    ("a variable that holds its path", own_case(f'me = os.path.expanduser("{OWN_PATH}")',
                                                'run_quiet([me, "nav", "next"])')),
    ("a variable that holds a variable that holds it", own_case("me = __file__", "again = me",
                                                                'run_quiet([again, "nav", "next"])')),
    ("a variable of the script that holds it",
     own_case('run_quiet([ME, "nav", "next"])').replace("import subprocess\n", f'import subprocess\nME = "{OWN_PATH}"\n', 1)),
    ("a variable given it with others at once", own_case("me, x = __file__, 1", 'run_quiet([me, "nav", "next"])')),
    ("__file__", own_case('subprocess.run([__file__, "nav", "next"])')),
    ("sys.argv[0]", own_case('run_quiet([sys.argv[0], "nav", "next"])', imports="import sys\n")),
    ("sys.argv whole", own_case("run_quiet(sys.argv)", imports="import sys\n")),
    ("sys.argv sliced from its start", own_case("run_quiet(sys.argv[:1])", imports="import sys\n")),
    ("the interpreter with its path", own_case('run_quiet(["/usr/bin/python3", "-I", __file__, "nav", "next"])')),
    ("the interpreter with its path written in the script",
     own_case(f'run_quiet(["python3", "-I", "/etc/skel{OWN_PATH[1:]}", "nav", "next"])')),
    ("its path after env", own_case(f'run_quiet(["env", os.path.expanduser("{OWN_PATH}")])')),
    ("an argument list held in a name", own_case('argv = [__file__, "nav", "next"]', "run_quiet(argv)")),
    ("its path appended to an argument list", own_case('argv = ["python3", "-I"]', "argv.append(__file__)",
                                                       "run_quiet(argv)")),
    ("its path as the executable", own_case('subprocess.run(["swaymsg", "-q", "mode", "default"], '
                                            f'executable=os.path.expanduser("{OWN_PATH}"))')),
    ("__file__ as the executable", own_case('subprocess.run(["swaymsg", "-q", "mode", "default"], '
                                            'executable=__file__)')),
    ("__file__ in place of an argument list", own_case("subprocess.run(__file__)")),
    ("a variable in place of an argument list", own_case("me = __file__", "again = me", "subprocess.run(again)")),
    ("its path as text, written in the script", own_case(f'run_quiet(["gtk-launch", "--", "{OWN_PATH}"])')),
    ("its path as text, from sys.argv", own_case('run_quiet(["gtk-launch", "--", sys.argv[0]])', imports="import sys\n")),
    # the forms that the re-check T-23 found without a case (plan 0009 T-24), each as text, so refused by R-55 alone
    ("sys.argv read from its end", own_case('run_quiet(["gtk-launch", "--", sys.argv[-1]])', imports="import sys\n")),
    ("sys.argv sliced backwards from a later word", own_case('run_quiet(["gtk-launch", "--", sys.argv[1::-1][1]])',
                                                             imports="import sys\n")),
    ("an augmented assignment that adds it", own_case('me = ""', "me += __file__", 'run_quiet(["gtk-launch", "--", me])')),
    ("its bare name in a longer expression", own_case('home = os.path.expanduser("~/.config/eww/scripts/")',
                                                      'run_quiet(["gtk-launch", "--", home + "apps"])')),
]] + [
    # finding L-1 of the re-check T-20: the third sub-rule judged the file name in the own path of a start; since R-55 no
    # name is accepted there, the script's own no more than another script's
    ("another script of the session by the script's own folder", "starts the session's script dash",
     own_case(f'subprocess.run([{SELF_TEST_OWN_FOLDER}"dash"), "clear-message", "x"])')),
    ("the script itself by its own folder", "starts the session's script apps",
     own_case(f'subprocess.run([{SELF_TEST_OWN_FOLDER}"apps"), "clear-message", "x"])')),
]


def yuck_launcher(cmd):
    """A launcher whose search field runs `cmd` (written as in eww.yuck)."""
    return f'(defwidget launcher [] (box (input :onchange "{cmd}")))'


# (case, whether the check must fail on it, kind of text, text): kind "yuck" (a body after SELF_TEST_HEAD, no
# exception), "yuck-exc" (with SELF_TEST_EXCEPTIONS), "python" or "shell" (a script of the launcher)
SHELL_SELF_TESTS = [
    # R-28: the placeholder in any form, in any widget's command
    ("a placeholder in an input", True, "yuck", yuck_launcher("~/.config/eww/scripts/apps search '{}'")),
    ("a bare placeholder in a slider", True, "yuck", '(defwidget a [] (scale :onchange "brightnessctl set {}%"))'),
    ("a numbered placeholder", True, "yuck", '(defwidget a [] (eventbox :onhover "echo {0} {1} > f"))'),
    ("a placeholder in double quotes", True, "yuck", r'(defwidget a [] (scale :onchange "x \"{}\""))'),
    ("a placeholder in an expression", True, "yuck", '(defwidget a [] (scale :onchange {true ? "x {}" : "y"}))'),
    ("a placeholder built by concatenation", True, "yuck", '(defwidget a [] (scale :onchange {"x {" + "}"}))'),
    ("a placeholder through a parameter", True, "yuck",
     '(defwidget b [cmd] (scale :onchange cmd)) (defwidget a [] (b :cmd "x {}"))'),
    ("a placeholder in an interpolated string", True, "yuck", "(defwidget a [] (scale :onchange \"x ${'{}'}\"))"),
    ("a placeholder in a custom widget's command attribute", True, "yuck",
     '(defwidget b [onchange] (scale :onchange onchange)) (defwidget a [] (b :onchange "x {0}"))'),
    # R-29: only declared fields, directly, through a parameter, through a for variable
    ("the search text", True, "yuck", '(defwidget a [] (button :onclick "x ${query}" "y"))'),
    ("the confirmation message", True, "yuck", '(defwidget a [] (button :onclick "x ${lmsg}" "y"))'),
    ("an application's name directly", True, "yuck",
     '(defwidget a [] (box (for r in results (button :onclick "x ${r.name}" "y"))))'),
    ("an application's name through a parameter", True, "yuck",
     '(defwidget t [id name] (button :onclick "apps launch ${name}" "y")) '
     '(defwidget a [] (box (for r in results (t :id {r.q} :name {r.name}))))'),
    ("an application's name through two parameters", True, "yuck",
     '(defwidget u [n] (button :onclick "x ${n}" "y")) (defwidget t [m] (u :n m)) '
     '(defwidget a [] (box (for r in pinned (t :m {r.name}))))'),
    ("a name through a for variable over a parameter", True, "yuck",
     '(defwidget t [items] (box (for r in items (button :onclick "x ${r.name}" "y")))) '
     '(defwidget a [] (t :items results))'),
    ("the token's neighbour field renamed", True, "yuck",
     '(defwidget a [] (box (for r in results (button :onclick "x ${r.qq}" "y"))))'),
    ("a field by a computed key", True, "yuck",
     '(defwidget a [k] (box (for r in results (button :onclick "x ${r[k]}" "y"))))'),
    ("a field of a function's result", True, "yuck",
     "(defwidget a [] (box (for r in results (button :onclick \"x ${jq(r, '.x').q}\" \"y\"))))"),
    ("a function that reads the environment", True, "yuck",
     "(defwidget a [] (button :onclick \"x ${get_env('X')}\" \"y\"))"),
    ("a command held in a variable", True, "yuck", '(defvar c "echo") (defwidget a [] (button :onclick c "y"))'),
    ("a command built in a parameter from the search text", True, "yuck",
     '(defwidget b [cmd] (button :onclick cmd "y")) (defwidget a [] (b :cmd "apps search ${query}"))'),
    ("a declared field of another definition", True, "yuck",
     '(defvar results2 "[]") (defwidget a [] (box (for r in results2 (button :onclick "x ${r.q}" "y"))))'),
    ("a redefined declared variable", True, "yuck",
     '(defvar pinned "[1]") (defwidget a [] (box (for r in pinned (button :onclick "x ${r.q}" "y"))))'),
    ("an undefined name", True, "yuck", '(defwidget a [] (button :onclick "x ${nothing}" "y"))'),
    ("a hyphenated name", True, "yuck", '(defwidget a [] (button :onclick "x ${dock-apps}" "y"))'),
    ("a command given as a form", True, "yuck", '(defwidget a [] (button :onclick (box) "y"))'),
    ("a variable that interpolates", True, "yuck", '(defpoll p :interval "1s" "echo ${query}")'),
    ("an include", True, "yuck", '(include "./other.yuck")'),
    ("a literal widget", True, "yuck", '(defwidget a [] (literal :content query))'),
    ("a glued comment", True, "yuck", '(defwidget a [] (button :class x;y :onclick "x ${query}"\n"y"))'),
    ("a single-quoted command", True, "yuck", "(defwidget a [] (button :onclick 'x' \"y\"))"),
    ("a command attribute spelled with a hyphen", True, "yuck", '(defwidget a [] (button :on-click "x ${query}" "y"))'),
    ("a window parameter not declared", True, "yuck",
     '(defwidget b [m] (button :onclick "x ${m}" "y")) (defwindow w [m] (b :m m))'),
    ("the token", False, "yuck",
     '(defwidget t [id] (button :onclick "~/.config/eww/scripts/apps launch ${id}" "y")) '
     '(defwidget a [] (box (for r in results (t :id {r.q})) (for p in pinned (t :id {p.q}))))'),
    ("the token and a boolean in an expression", False, "yuck",
     '(defwidget t [id builtin] (button :onclick {builtin ? "launch ${id}" : "apps launch ${id}"} "y")) '
     '(defwidget a [] (box (for d in dock_apps (t :id {d.q} :builtin {d.builtin}))))'),
    ("fixed names through parameters", False, "yuck",
     '(defwidget t [action cmd] (button :onclick "toggle ${action}; ${cmd} &" "y")) '
     '(defwidget a [] (t :action "wifi" :cmd "sh -c \'a | b\'"))'),
    ("a declared window parameter", False, "yuck",
     '(defwidget b [mon] (eventbox :onhover "popopen cal cal ${mon}")) (defwindow bar [mon] (b :mon mon))'),
    ("a name only drawn", False, "yuck",
     '(defwidget a [] (box (for r in results (button :onclick "x ${r.q}" (label :text {r.name})))))'),
    ("the widget's value as $1", False, "yuck", r'(defwidget a [] (scale :onchange "audio set sink \"$1\""))'),
    # R-30: the exceptions are exact
    ("an exception used", False, "yuck-exc",
     '(defwidget wsx [] (box (for ws in workspaces (button :onclick "swaymsg workspace ${ws.name}" "y"))))'),
    ("an exception unused", True, "yuck-exc", '(defwidget wsx [] (box))'),
    ("an exception's command reworded", True, "yuck-exc",
     '(defwidget wsx [] (box (for ws in workspaces (button :onclick "swaymsg  workspace ${ws.name}" "y"))))'),
    ("an exception's command in another widget", True, "yuck-exc",
     '(defwidget wsx [] (box (for ws in workspaces (button :onclick "swaymsg workspace ${ws.name}" "y")))) '
     '(defwidget wsy [] (box (for ws in workspaces (button :onclick "swaymsg workspace ${ws.name}" "y"))))'),
    ("an exception's command reading something else", True, "yuck-exc",
     '(defwidget wsx [] (box (for ws in results (button :onclick "swaymsg workspace ${ws.name}" "y"))))'),
    ("an exception's variable redefined", True, "yuck-exc",
     '(defvar workspaces "[]") (defwidget wsx [] (box (for ws in workspaces (button :onclick '
     '"swaymsg workspace ${ws.name}" "y"))))'),
    # [value-text] and [positional]
    ("the search text as $1 to a script", False, "yuck", yuck_launcher(r'~/.config/eww/scripts/apps search \"$1\"')),
    ("the search text to a program that is not a script", True, "yuck", yuck_launcher(r'xdg-open \"$1\"')),
    ("Enter's text to a script detached with setsid -f", False, "yuck",
     yuck_launcher(r'setsid -f ~/.config/eww/scripts/apps run \"$1\"')),
    ("setsid -f before a program that is not a script", True, "yuck", yuck_launcher(r'setsid -f sh -c \"$1\"')),
    ("setsid without -f", True, "yuck", yuck_launcher(r'setsid ~/.config/eww/scripts/apps run \"$1\"')),
    ("setsid with another option", True, "yuck", yuck_launcher(r'setsid -w ~/.config/eww/scripts/apps run \"$1\"')),
    ("another wrapper before the script", True, "yuck", yuck_launcher(r'nohup ~/.config/eww/scripts/apps run \"$1\"')),
    ("the search text to eval", True, "yuck", yuck_launcher(r'eval \"$1\"')),
    ("the search text to a shell", True, "yuck", yuck_launcher(r'sh -c \"$1\"')),
    ("the search text after a separator", True, "yuck",
     yuck_launcher(r'~/.config/eww/scripts/apps search \"$1\"; eval \"$1\"')),
    ("the search text unquoted", True, "yuck", yuck_launcher(r"~/.config/eww/scripts/apps search $1")),
    ("the search text in single quotes", True, "yuck", yuck_launcher(r"~/.config/eww/scripts/apps search '$1'")),
    ("the search text to a script that does not exist", True, "yuck",
     yuck_launcher(r'~/.config/eww/scripts/nothing search \"$1\"')),
    ("the search text read from the command line", True, "yuck",
     yuck_launcher(r"~/.config/eww/scripts/apps search </proc/$$/cmdline")),
    ("the search text in a command substitution", True, "yuck",
     r'(defwidget a [] (scale :onchange "x \"$(echo $1)\""))'),
    ("a positional parameter unquoted", True, "yuck", r'(defwidget a [] (scale :onchange "x $1"))'),
    # R-42: an input's text goes only to the launcher's script, as the one word "$1" after search or run
    ("the input's text to another script", True, "yuck", yuck_launcher(r'~/.config/eww/scripts/audio set sink \"$1\"')),
    ("the input's text after another word", True, "yuck", yuck_launcher(r'~/.config/eww/scripts/apps launch \"$1\"')),
    ("the input's text inside a longer word", True, "yuck", yuck_launcher(r'~/.config/eww/scripts/apps search \"x$1\"')),
    ("the input's text glued after", True, "yuck", yuck_launcher(r'~/.config/eww/scripts/apps search \"$1\"x')),
    ("the input's text twice", True, "yuck", yuck_launcher(r'~/.config/eww/scripts/apps search \"$1\" \"$1\"')),
    ("a word after the input's text", True, "yuck", yuck_launcher(r'~/.config/eww/scripts/apps run \"$1\" now')),
    ("the input's second value", True, "yuck", yuck_launcher(r'~/.config/eww/scripts/apps search \"$2\"')),
    ("an input command that reads no text", True, "yuck", yuck_launcher(r'~/.config/eww/scripts/dash close')),
    ("an input command given as an expression", True, "yuck",
     '(defwidget launcher [] (box (input :onchange {"~/.config/eww/scripts/apps search \\"$1\\""})))'),
    ("Enter's text to run as written", False, "yuck",
     '(defwidget launcher [] (box (input :onaccept "setsid -f ~/.config/eww/scripts/apps run \\"$1\\"")))'),
    ("a launcher widget starting an input program", True, "yuck",
     '(defwidget launcher [] (button :onclick "fuzzel --dmenu" "y"))'),
    # R-36: the cases of the earlier rule for audio devices, judged by this rule
] + [("device: " + case, must_fail, "yuck", body) for case, body, must_fail in [
    ("name in single quotes", '(defwidget devices [kind items] (box (for d in items (button :onclick '
     '"audio default ${kind} \'${d.name}\'" "x")))) (defwindow w (devices :kind "sink" :items {adev.sinks}))', True),
    ("description", '(defwidget devs [items] (box (for d in items (button :onclick "x ${d.desc}" "y")))) '
     '(defwindow w (devs :items {adev.sources}))', True),
    ("index by a string", '(defwidget a [] (box (for d in {adev.sinks} (button :onclick "x ${d[\'name\']}" "y"))))',
     True),
    ("index by a computed key", '(defwidget a [k] (box (for d in {adev.sinks} (button :onclick "x ${d[k]}" "y"))))',
     True),
    ("the global itself", '(defwidget a [] (button :onrightclick "x ${adev.sinks[0].name}" "y"))', True),
    ("through a parameter", '(defwidget b [cmd] (button :onclick cmd "y")) '
     '(defwidget c [] (box (for d in {adev.sources} (b :cmd "set ${d.name}"))))', True),
    ("an expression command", '(defwidget a [] (box (for d in {adev.sinks} '
     '(button :onclick {d.default ? "" : "set ${d.desc}"} "y"))))', True),
    ("the whole device", '(defwidget a [] (box (for d in {adev.sinks} (button :onmiddleclick "set ${d}" "y"))))', True),
    ("a jq call", '(defwidget a [] (box (for d in {adev.sinks} (button :onclick "x ${jq(d, \'.name\')}" "y"))))', True),
    ("on change", '(defwidget a [] (box (for d in {adev.sinks} (scale :onchange "x ${d.name} {}"))))', True),
    ("a field of the name", '(defwidget a [] (box (for d in {adev.sinks} (button :onclick "x ${d.name.id}" "y"))))',
     True),
    ("a field of the description", '(defwidget a [] (box (for d in {adev.sinks} '
     '(button :onclick "x ${d.desc.default}" "y"))))', True),
    ("a field of the id", '(defwidget a [] (box (for d in {adev.sinks} (button :onclick "x ${d.id.x}" "y"))))', True),
    ("the global with a longer path", '(defwidget a [] (button :onclick "x ${adev.sinks[0].id.x}" "y"))', True),
    ("the global through a name", '(defwidget a [] (button :onclick "x ${adev.sinks[0].name.id}" "y"))', True),
    ("the global without an index", '(defwidget a [] (button :onclick "x ${adev.sinks.id}" "y"))', True),
    ("the global indexed without a list", '(defwidget a [] (button :onclick "x ${adev[0].id}" "y"))', True),
    ("a list through a parameter, its name", '(defwidget b [items] (button :onclick "x ${items[0].name}" "y")) '
     '(defwindow w (b :items {adev.sinks}))', True),
    ("a device through a parameter, its name", '(defwidget b [dev] (button :onclick "x ${dev.name}" "y")) '
     '(defwidget c [] (box (for d in {adev.sinks} (b :dev d))))', True),
    ("a raw pactl poll, its name", '(defpoll raw :interval "2s" "pactl -f json list sinks") '
     '(defwidget a [] (box (for d in raw (button :onclick "x ${d.name}" "y"))))', True),
    ("another call of the audio script", '(defpoll s :interval "1s" "~/.config/eww/scripts/audio sink") '
     '(defwidget a [] (button :onclick "x ${s.muted}" "y"))', True),
    ("a wpctl poll itself", '(defpoll w :interval "1s" "wpctl status") (defwidget a [] (button :onclick "x ${w}" "y"))',
     True),
    ("a pw-dump listener through a parameter", '(deflisten pw "pw-dump --monitor") (defwidget b [cmd] '
     '(button :onclick cmd "y")) (defwidget c [] (box (for n in pw (b :cmd "x ${n.info}"))))', True),
    ("a pw-cli defvar", '(defvar pc "pw-cli ls Node") (defwidget a [] (button :onclick "x ${pc}" "y"))', True),
    ("the id", '(defwidget devices [kind items] (box (for d in items (button :onclick '
     '"audio default ${kind} ${d.id}" "x")))) (defwindow w (devices :kind "sink" :items {adev.sinks}))', False),
    ("the id through a parameter", '(defwidget b [cmd] (button :onclick cmd "y")) '
     '(defwidget c [] (box (for d in {adev.sources} (b :cmd "set ${d.id}"))))', False),
    ("a label shows the description", '(defwidget a [] (box (for d in {adev.sinks} '
     '(button :onclick "x ${d.id}" (label :text "${d.desc}")))))', False),
    # judged otherwise than by the earlier rule: a workspace name is no declared field (only the exact commands of
    # finding 0008 may read one), and a variable not declared is not followed at all
    ("a name that is not a device", '(defwidget a [] (box (for ws in workspaces '
     '(button :onclick "swaymsg workspace ${ws.name}" "y"))))', True),
    ("the global spelled out", '(defwidget a [] (button :onclick "x ${adev.sinks[0].id} ${adev.sources[1].id}" '
     '"y"))', False),
    ("the default flag, which no command of eww.yuck reads and so is not declared",
     '(defwidget a [] (button :onclick "x ${adev.sources[1].default}" "y"))', True),
    ("a list through a parameter, its id", '(defwidget b [items] (button :onclick "x ${items[0].id}" "y")) '
     '(defwindow w (b :items {adev.sinks}))', False),
    ("a raw pactl poll, its id", '(defpoll raw :interval "2s" "pactl -f json list sinks") '
     '(defwidget a [] (box (for d in raw (button :onclick "x ${d.id}" "y"))))', True),
]] + [
    # R-31 and R-38: the launcher's scripts
    ("a Python launcher as written", False, "python", SELF_TEST_PY),
    # R-31 as replaced on 2026-11-25: no shell at all, whatever its command
    ("a shell with a fixed command string", True, "python",
     py_case(SELF_TEST_SAY, '''["sh", "-c", 'sleep 2; [ "$(eww get m)" = "$1" ] && eww update m=""', "sh", text]''')),
    ("a shell started with a built string", True, "python", py_case(SELF_TEST_SAY, '["sh", "-c", "eww update m=" + text]')),
    ("a shell started with an f-string", True, "python", py_case(SELF_TEST_SAY, "['sh', '-c', f'echo {text}']")),
    ("a shell by its full path", True, "python", py_case(SELF_TEST_SAY, '["/bin/sh", "-c", "x"]')),
    ("bash with a built string", True, "python", py_case(SELF_TEST_SAY, '["bash", "-c", text]')),
    ("a shell reading a script file", True, "python", py_case(SELF_TEST_SAY, '["sh", "clear.sh", text]')),
    ("the shell named dash", True, "python", py_case(SELF_TEST_SAY, '["dash", "-c", "x"]')),
    ("a shell held in a name", True, "python",
     py_case("    subprocess.Popen(" + SELF_TEST_SAY + ")\n", "    shell = 'sh'\n    subprocess.Popen([shell, 'x'])\n")),
    # Q-19 of feature 0009: no script of the session either, by whatever path, with whatever arguments
    ("the launcher closed through dash, with literal arguments", True, "python",
     close_case("    run_quiet([" + SELF_TEST_HERE + '"dash"), "close"], timeout=10)\n')),
    ("the session's script launch, with literal arguments", True, "python",
     close_case("    run_quiet([" + SELF_TEST_HERE + '"launch"), "terminal"])\n')),
    ("the session's script dash given a value", True, "python",
     close_case("    run_quiet([" + SELF_TEST_HERE + '"dash"), "close", app])\n')),
    ("the session's script by its absolute path", True, "python",
     close_case('    run_quiet(["/etc/skel/.config/eww/scripts/launch", "terminal"])\n')),
    ("the session's script by a path under the home", True, "python",
     close_case('    run_quiet([os.path.expanduser("~/.config/eww/scripts/dash"), "close"])\n')),
    ("an allowed name by an absolute path", True, "python",
     close_case('    run_quiet(["/usr/bin/eww-wayland", "close", "launcher"])\n')),
    ("an allowed name by a relative path", True, "python",
     close_case('    run_quiet(["./swaymsg", "-q", "mode", "default"])\n')),
    ("the session's script held in a variable", True, "python",
     close_case("    script = " + SELF_TEST_HERE + '"dash")\n    run_quiet([script, "close"])\n')),
    ("the session's script's name held in a variable", True, "python",
     close_case('    name = "dash"\n    run_quiet([' + SELF_TEST_HERE + 'name), "close"])\n')),
    ("the session's script through env", True, "python",
     close_case('    run_quiet(["env", ' + SELF_TEST_HERE + '"dash"), "close"])\n')),
    ("the session's script through /usr/bin/env", True, "python",
     close_case('    run_quiet(["/usr/bin/env", "dash", "close"])\n')),
    ("the session's script through exec -a", True, "python",
     close_case('    run_quiet(["exec", "-a", "apps", ' + SELF_TEST_HERE + '"dash"), "close"])\n')),
    ("the session's script under the name of an allowed program", True, "python",
     close_case('    run_quiet(["swaymsg", "-q", "mode", "default"], executable=' + SELF_TEST_HERE + '"dash"))\n')),
    ("the image's eww, a shell script", True, "python", close_case('    run_quiet(["eww", "close", "launcher"])\n')),
    # R-55 (each spelling of it: PY_REASON_TESTS)
    ("the launcher's own script restarting itself", True, "python",
     close_case("    run_quiet([" + SELF_TEST_HERE + '"apps"), "clear-message", text])\n')),
    # neither is the script's own file: a message that is the word, an argument the script was given
    ("a message that is the script's name", False, "python",
     close_case('    run_quiet(["notify-send", "--app-name=Launcher", "--", "apps"])\n')),
    ("an argument the script was given", False, "python",
     close_case('    run_quiet(["gtk-launch", "--", sys.argv[2]])\n').replace("import os\n", "import os\nimport sys\n", 1)),
] + [
    (f"the allowed program {name}", False, "python", close_case(f"    run_quiet({argv})\n"))
    for name, argv in sorted(SELF_TEST_ALLOWED.items())
] + [
    ("shell=True at the wrapper's caller", True, "python",
     py_case("run_quiet(argv)", "run_quiet(argv, shell=True)")),
    ("shell=True directly", True, "python",
     py_case('subprocess.Popen(["gtk-launch", "--", app])', 'subprocess.Popen(["gtk-launch", "--", app], shell=True)')),
    ("executable= replaces the program", True, "python",
     py_case('subprocess.Popen(["gtk-launch", "--", app])', 'subprocess.Popen(["gtk-launch", "--", app], executable="/bin/sh")')),
    ("keywords with ** at the caller", True, "python", py_case("run_quiet(argv)", "run_quiet(argv, **opts)")),
    ("os.system", True, "python", py_case("    run_quiet(argv)\n", "    os.system('notify-send ' + title)\n")),
    ("os.popen", True, "python", py_case("    run_quiet(argv)\n", "    os.popen(title)\n")),
    ("subprocess.getoutput", True, "python", py_case("    run_quiet(argv)\n", "    subprocess.getoutput(title)\n")),
    ("os.execvp", True, "python", py_case("    run_quiet(argv)\n", "    os.execvp('x', [title])\n")),
    ("the window manager given a value", True, "python",
     py_case('"launcher" if text else "launcher-pinned"]', 'text]')),
    ("the window manager told to exec", True, "python",
     py_case('["swaymsg", "-q", "mode", "launcher" if text else "launcher-pinned"]', '["swaymsg", "exec", app]')),
    ("an argument list built at run time", True, "python", py_case("run_quiet(argv)", "run_quiet(argv + [])")),
    ("an argument list changed at its head", True, "python",
     py_case("argv.append(body)", "argv.insert(0, body)")),
    ("a wrapper that changes its argument list", True, "python",
     py_case("    try:\n        return subprocess.run(argv,", "    argv = ['sh', '-c', argv[0]]\n    try:\n"
             "        return subprocess.run(argv,")),
    ("a program from the environment", True, "python",
     py_case('subprocess.Popen(["gtk-launch", "--", app])', 'subprocess.Popen([os.environ.get("P"), "--", app])')),
    ("a program the check does not know", True, "python",
     py_case('["notify-send", "--app-name=Launcher", "--", title]', '["xdg-open", "--", title]')),
    ("a program through env", True, "python", py_case('["notify-send", "--app-name=Launcher", "--", title]', '["env", "sh", "-c", title]')),
    ("an input program", True, "python", py_case('["notify-send", "--app-name=Launcher", "--", title]', '["fuzzel", "--dmenu"]')),
    ("a sibling that is not a launcher script", True, "python",
     close_case("    run_quiet([" + SELF_TEST_HERE + '"panic")])\n')),
    ("eww with an unknown command", True, "python", py_case('["eww-wayland", "update",', '["eww-wayland", text,')),
    ("subprocess imported under another name", True, "python",
     py_case("import subprocess\n", "import subprocess as sp\n")),
    ("a function imported from subprocess", True, "python",
     py_case("import subprocess\n", "import subprocess\nfrom subprocess import run\n")),
    ("the module given another name", True, "python", py_case("import subprocess\n", "import subprocess\nsp = subprocess\n")),
    ("subprocess.Popen given another name", True, "python",
     py_case("import subprocess\n", "import subprocess\nrun = subprocess.Popen\n")),
    ("getattr on subprocess", True, "python",
     py_case("    run_quiet(argv)\n", "    getattr(subprocess, 'Popen')(title, shell=True)\n")),
    ("eval", True, "python", py_case("    run_quiet(argv)\n", "    eval(title)\n")),
    ("__import__", True, "python", py_case("    run_quiet(argv)\n", "    __import__('os').system(title)\n")),
    ("a socket to the window manager", True, "python", py_case("import os\n", "import os\nimport socket\n")),
    ("asyncio", True, "python", py_case("import os\n", "import os\nimport asyncio\n")),
    ("the argument list by keyword", True, "python",
     py_case('subprocess.Popen(["gtk-launch", "--", app])', 'subprocess.Popen(args=["sh", "-c", app])')),
    ("a wrapper given another name", True, "python",
     py_case("    run_quiet(argv)\n", "    w = run_quiet\n    w(['sh', '-c', title])\n")),
    ("a wrapper called as a method", True, "python",
     py_case("    run_quiet(argv)\n", "    self.run_quiet(['sh', '-c', title])\n")),
    ("a chain of special attributes", True, "python",
     py_case("    run_quiet(argv)\n", "    ().__class__.__base__.__subclasses__()\n")),
    # the one use of ctypes allowed (GLib's lookup of a desktop entry, R-10), and every way out of it
    ("ctypes imported at the top of the script", True, "python", py_case("import os\n", "import os\nimport ctypes\n")),
    ("ctypes imported in another function", True, "python",
     py_case("def notify(title, body=\"\"):\n", "def notify(title, body=\"\"):\n    import ctypes\n")),
    ("ctypes under another name", True, "python", py_case("    import ctypes\n", "    import ctypes as c\n")),
    ("from ctypes import", True, "python", py_case("    import ctypes\n", "    from ctypes import CDLL\n")),
    ("another library", True, "python", py_case('ctypes.CDLL("libgio-2.0.so.0")', 'ctypes.CDLL("libc.so.6")')),
    ("a library named at run time", True, "python", py_case('ctypes.CDLL("libgio-2.0.so.0")', "ctypes.CDLL(ident)")),
    ("a library loaded another way", True, "python",
     py_case('ctypes.CDLL("libgio-2.0.so.0")', 'ctypes.cdll.LoadLibrary("libgio-2.0.so.0")')),
    ("a symbol that spawns", True, "python",
     py_case("    gio.g_object_unref(info)\n", "    gio.g_object_unref(info)\n    gio.g_spawn_command_line_async(path)\n")),
    ("a symbol reached by name", True, "python",
     py_case("    gio.g_object_unref(info)\n", "    gio['system'](path)\n")),
    ("the library handle given away", True, "python",
     py_case("    gio.g_object_unref(info)\n", "    lib = gio\n    lib.system(path)\n")),
    ("another ctypes attribute", True, "python",
     py_case("    gio.g_object_unref(info)\n", "    ctypes.cast(info, ctypes.c_char_p)\n")),
    ("a type used for more than a value", True, "python",
     py_case("    gio.g_object_unref(info)\n", "    ctypes.c_char_p.from_address(info)\n")),
    ("a symbol made into another function", True, "python",
     py_case("    gio.g_object_unref(info)\n", "    new.from_address(info)(path)\n")),
    ("a symbol rebound", True, "python",
     py_case("    gio.g_object_unref(info)\n", "    new = run_quiet\n    new(['sh', '-c', path])\n")),
    # finding L-4 of the re-check T-7: the declaration is the only place for a type, and holds types only
    ("a type bound to a name", True, "python",
     py_case("    gio.g_object_unref(info)\n", "    t = ctypes.c_void_p\n    t.from_address(0)\n")),
    ("a type bound to a name and never used", True, "python",
     py_case("    gio.g_object_unref(info)\n", "    gio.g_object_unref(info)\n    t = ctypes.c_void_p\n")),
    ("a type in a tuple elsewhere", True, "python",
     py_case("    gio.g_object_unref(info)\n", "    gio.g_object_unref(info)\n    k = (ctypes.c_char_p,)\n")),
    ("a callable restype in the declaration", True, "python",
     py_case("new.restype, new.argtypes = ctypes.c_void_p, [ctypes.c_char_p]",
             "new.restype, new.argtypes = notify, [ctypes.c_char_p]")),
    ("a function of the os module as restype", True, "python",
     py_case("get.restype, get.argtypes = ctypes.c_char_p, [ctypes.c_void_p]",
             "get.restype, get.argtypes = os.fsdecode, [ctypes.c_void_p]")),
    ("a callable restype set alone", True, "python",
     py_case("    unref.restype = None\n", "    unref.restype = os.fsdecode\n")),
    ("a class with its own conversion in argtypes", True, "python",
     py_case("    unref.argtypes = [ctypes.c_void_p]\n",
             "    class E:\n        from_param = staticmethod(say)\n    unref.argtypes = [E]\n")),
    ("a class beside a type in argtypes", True, "python",
     py_case("    unref.argtypes = [ctypes.c_void_p]\n", "    unref.argtypes = [ctypes.c_void_p, notify]\n")),
    ("argtypes built at run time", True, "python",
     py_case("    unref.argtypes = [ctypes.c_void_p]\n", "    unref.argtypes = list([ctypes.c_void_p])\n")),
    ("argtypes as a tuple", True, "python",
     py_case("    unref.argtypes = [ctypes.c_void_p]\n", "    unref.argtypes = (ctypes.c_void_p,)\n")),
    ("a chained declaration", True, "python",
     py_case("    unref.restype = None\n", "    unref.restype = get.restype = ctypes.c_char_p\n")),
    ("another loader of the library", True, "python",
     py_case('ctypes.CDLL("libgio-2.0.so.0")', 'ctypes.PyDLL("libgio-2.0.so.0")')),
    ("env= at a spawn", True, "python",
     py_case('subprocess.Popen(["gtk-launch", "--", app])', 'subprocess.Popen(["gtk-launch", "--", app], env={"LD_PRELOAD": app})')),
    # finding M-2 of plan 0009's re-check T-12: the forms the re-check passed and others of their class; each passed the
    # check before the fix round T-15, except sys.modules, a module's name bound to another module, an argument list
    # given starred, and eww open-many, daemon and reload, which rules of that check refused already
    # a module object reached by another way than its own name
    ("a module reached through os.path", True, "python", notify_case("os.path.os.system(title)")),
    ("a module reached through another module", True, "python",
     notify_case("glob.os.system(title)", imports="import glob\n")),
    ("a module's private alias", True, "python",
     notify_case("tempfile._os.execvp('sh', ['sh', '-c', title])", imports="import tempfile\n")),
    ("sys.modules through another module", True, "python",
     notify_case("configparser.sys.modules['os'].system(title)", imports="import configparser\n")),
    ("sys.modules", True, "python", notify_case("sys.modules['os'].system(title)", imports="import sys\n")),
    ("operator.methodcaller on a module reached through another", True, "python",
     notify_case("operator.methodcaller('system', title)(glob.os)", imports="import glob\nimport operator\n")),
    ("a frame's globals", True, "python", notify_case("(x for x in ()).gi_frame.f_globals['os'].system(title)")),
    ("a special name of the module", True, "python", notify_case("__loader__.load_module('os').system(title)")),
    ("a module's name bound to another module", True, "python",
     notify_case("glob = os", "glob.glob(title)", imports="import glob\n")),
    ("a name imported from an allowed module", True, "python",
     notify_case("glob(title)", imports="from glob import glob\n")),
    ("help(), which pages through a shell", True, "python", notify_case("help(title)")),
    # positional arguments of a spawn call: the executable, shell=True
    ("an executable given by position", True, "python",
     py_case('subprocess.Popen(["gtk-launch", "--", app])', "subprocess.Popen(['swaymsg', '-q', 'mode', 'default'], -1, "
             "'/bin/sh')")),
    ("shell=True given by position", True, "python",
     py_case('subprocess.Popen(["gtk-launch", "--", app])', "subprocess.run(['notify-send', '--', 'x'], -1, None, None, None, "
             "None, None, True, True)")),
    ("an argument list given starred", True, "python",
     py_case('subprocess.Popen(["gtk-launch", "--", app])', "subprocess.Popen(*[['gtk-launch', '--', app]])")),
    ("a keyword outside the allow list", True, "python",
     py_case('subprocess.Popen(["gtk-launch", "--", app])', 'subprocess.Popen(["gtk-launch", "--", app], cwd=app)')),
    ("a keyword outside the allow list at the wrapper's caller", True, "python",
     py_case("run_quiet(argv)", "run_quiet(argv, pass_fds=(3,))")),
    # modules that the ban list did not name
    ("pydoc's pager", True, "python", notify_case("pydoc.pipepager('', 'sh -c ' + title)", imports="import pydoc\n")),
    ("_posixsubprocess", True, "python", notify_case("pass", imports="import _posixsubprocess\n")),
    ("platform", True, "python", notify_case("pass", imports="import platform\n")),
    # writes to the process environment, then an allowed program
    ("os.environ given a PATH", True, "python", notify_case("os.environ['PATH'] = title", "run_quiet(argv)")),
    ("os.environ given an LD_PRELOAD", True, "python",
     notify_case("os.environ['LD_PRELOAD'] = title", "run_quiet(argv)")),
    ("os.environ.update", True, "python", notify_case("os.environ.update(PATH=title)", "run_quiet(argv)")),
    ("os.putenv", True, "python", notify_case("os.putenv('LD_PRELOAD', title)", "run_quiet(argv)")),
    ("a deletion from os.environ", True, "python", notify_case("del os.environ['HOME']", "run_quiet(argv)")),
    # the widget program asked a command that starts it, or runs scripts
    ("eww open, which starts a daemon when none answers", True, "python",
     close_case('    run_quiet(["eww-wayland", "open", "launcher-wide", "--id", "launcher"])\n')),
    ("eww open-many", True, "python", close_case('    run_quiet(["eww-wayland", "open-many", "bar"])\n')),
    ("eww poll", True, "python", close_case('    run_quiet(["eww-wayland", "poll", "nt"])\n')),
    ("eww daemon", True, "python", close_case('    run_quiet(["eww-wayland", "daemon"])\n')),
    ("eww reload", True, "python", close_case('    run_quiet(["eww-wayland", "reload"])\n')),
] + [(case, True, "python", text) for case, text in PY_F1_FORMS + PY_OWN_FORMS] + [
    # finding L-c of the re-check T-16: the rule that a module's name is bound by its import alone, shown to fail on a
    # form that only it refuses (a parameter named like a module is no ast.Name, and its uses read like the module's)
    ("a module's name bound by a parameter", True, "python",
     py_edits(('def notify(title, body=""):', 'def notify(title, body="", subprocess=None):'),
              (SELF_TEST_NOTIFY, '    subprocess.run(argv)\n'))),
    ("a shell script of the launcher as written", False, "shell", SELF_TEST_SH),
    ("a prompt expansion", True, "shell", SELF_TEST_SH + 'echo "${x@P}"\n'),
    ("trap with an action built at run time", True, "shell", SELF_TEST_SH + 'trap "$x" EXIT\n'),
    ("awk given a program built at run time", True, "shell", SELF_TEST_SH + 'awk "{print $x}" f\n'),
    ("sed given a script built at run time", True, "shell", SELF_TEST_SH + 'sed "s/a/$x/e" f\n'),
    ("a shell from find", True, "shell", SELF_TEST_SH + 'find . -exec sh -c "$x" \\;\n'),
    ("eval", True, "shell", SELF_TEST_SH + 'eval "$x"\n'),
    ("bash -c with a built string", True, "shell", SELF_TEST_SH + 'bash -c "echo $x"\n'),
    ("sh -c with a variable", True, "shell", SELF_TEST_SH + 'sh -ec "$cmd"\n'),
    ("a shell held in a variable", True, "shell", SELF_TEST_SH + '"$SHELL" -c "$x"\n'),
    ("a shell after env", True, "shell", SELF_TEST_SH + 'env -i bash -c "$x"\n'),
    ("a shell reading its input", True, "shell", SELF_TEST_SH + 'echo "$x" | sh\n'),
    ("a shell reading a here-string", True, "shell", SELF_TEST_SH + 'bash <<<"$x"\n'),
    ("xargs into a fixed shell script", True, "shell", SELF_TEST_SH + "echo \"$x\" | xargs -I{} sh -c 'echo {}'\n"),
    ("source", True, "shell", SELF_TEST_SH + 'source "$x"\n'),
    ("the window manager told to exec", True, "shell", SELF_TEST_SH + 'swaymsg exec "$x"\n'),
    ("the window manager given a value", True, "shell", SELF_TEST_SH + 'swaymsg "workspace $x"\n'),
    ("i3-msg", True, "shell", SELF_TEST_SH + "i3-msg exec $x\n"),
    ("eval hidden after a quoted #", True, "shell", SELF_TEST_SH + 'echo "a #"; eval "$x"\n'),
    ("eval in a command substitution in a string", True, "shell", SELF_TEST_SH + 'y="$(eval "$x")"\n'),
    ("the window manager in a backquote", True, "shell", SELF_TEST_SH + "y=`swaymsg exec $x`\n"),
    ("the window manager given a substitution", True, "shell", SELF_TEST_SH + 'swaymsg exec "$(cat f)"\n'),
    ("an input program", True, "shell", SELF_TEST_SH + "fuzzel --dmenu </dev/null\n"),
    ("not a script the check can read", True, "shell", "#!/usr/bin/perl\nexec $x;\n"),
    ("a first line that names another file", True, "shell", SELF_TEST_SH.replace("bash\n", "bash /tmp/other\n", 1)),
    ("eval in $'...'", True, "shell", SELF_TEST_SH + "$'eval' \"$2\"\n"),
    ("eval by an escape in $'...'", True, "shell", SELF_TEST_SH + "$'\\x65val' \"$2\"\n"),
    ("eval after a quote in $'...'", True, "shell", SELF_TEST_SH + ": $'\\'' ; eval \"$2\" #'\n"),
    ("the same, continued on the next line", True, "shell", SELF_TEST_SH + ": $\\\n'\\'' ; eval \"$2\" #'\n"),
    ("a translated string", True, "shell", SELF_TEST_SH + 'echo $"x"\n'),
    ("eval by an alias", True, "shell", SELF_TEST_SH + "shopt -s expand_aliases\nalias ok=eval\nok \"$2\"\n"),
    ("an alias without its option", True, "shell", SELF_TEST_SH + "al''ias ok=eval\n"),
    ("an alias by the shell's own table", True, "shell", SELF_TEST_SH + "BASH_ALIASES[ok]=eval\n"),
    ("a here-document", True, "shell", SELF_TEST_SH + "cat <<E\n'\nE\neval \"$2\"\n"),
    ("a here-string", False, "shell", SELF_TEST_SH + 'read -r a <<<"$1"\n'),
]


def coded(line, at=1):
    """The launcher's script with a line put after its first `at` lines."""
    lines = SELF_TEST_PY.split("\n")
    return "\n".join(lines[:at] + [line] + lines[at:]).encode()


HIDDEN = b"# \\u000aimport os; os.system('touch M')"
# R-56, on the launcher's script in Python and in shell: (case, what the reason must hold or None when it is accepted, bytes)
SCRIPT_BYTE_TESTS = [
    ("python: a coding line that decodes escapes", "a coding line",
     SELF_TEST_PY.encode().replace(b"-I\n", b"-I\n# coding: raw_unicode_escape\n" + HIDDEN + b"\n", 1)),
    ("python: unicode_escape", "a coding line", coded("# -*- coding: unicode_escape -*-")),
    ("python: utf-7", "a coding line", coded("# coding: utf-7")),
    ("python: utf-7 by its alias", "a coding line", coded("#coding=U7")),
    ("python: an editor's line", "a coding line", coded("# vim: set fileencoding=utf-7 :")),
    ("python: utf-8, which changes nothing", "a coding line", coded("# coding: utf-8")),
    ("python: a form feed before the comment", "a coding line", coded("\f# coding: utf-7")),
    ("python: blanks before the comment", "a coding line", coded(" \t \f# coding:\tutf-7")),
    ("python: a coding line first", "line 1: a coding line", coded("# coding: utf-7", 0)),
    ("python: on the first line itself", "line 1: a coding line",
     SELF_TEST_PY.encode().replace(b"-I\n", b"-I # coding: utf-7\n", 1)),
    ("python: a carriage return that ends the first line", "line 1: a carriage return",
     SELF_TEST_PY.encode().replace(b"-I\n", b"-I\r\n", 1)),
    ("python: a carriage return that ends a comment", "a carriage return",
     SELF_TEST_PY.encode() + b"# \rimport os\n"),
    ("python: a carriage return in a string", "a carriage return", SELF_TEST_PY.encode() + b'"""\r"""\n'),
    ("python: a null character", "a null character", SELF_TEST_PY.encode() + b"# \0\n"),
    ("python: a byte order mark", "a byte order mark", b"\xef\xbb\xbf" + SELF_TEST_PY.encode()),
    ("python: a coding line after a byte order mark", "a coding line", b"\xef\xbb\xbf# coding: utf-8\n"),
    ("python: a byte that is not UTF-8", "not valid UTF-8 (0xe9)", SELF_TEST_PY.encode() + b"# \xe9t\xe9\n"),
    ("python: a coding line on the third line, which Python passes over", None, coded("# coding: utf-7", 2)),
    ("python: the word without a name after it", None, coded("# the coding of the list: see below")),
    ("python: text that is not ASCII, in UTF-8", None, coded("# d\u00e9j\u00e0 \u2500 \U0001f98a")),
    ("shell: a null inside a word", "a null character", SELF_TEST_SH.encode() + b'e\0val "$1"\n'),
    ("shell: a null after the first line's program", "line 1: a null character",
     SELF_TEST_SH.encode().replace(b"bash\n", b"bash\0\n", 1)),
    ("shell: a carriage return that ends a comment for one reader only", "a carriage return",
     SELF_TEST_SH.encode() + b"# x \r: '\neval \"$1\"\n# '\n"),
    ("shell: a carriage return at the end of a line", "a carriage return", SELF_TEST_SH.encode() + b"exit 0\r\n"),
    ("shell: a coding line", "a coding line", SELF_TEST_SH.encode().replace(b"bash\n", b"bash\n# coding: utf-7\n", 1)),
    ("shell: a byte order mark", "a byte order mark", b"\xef\xbb\xbf" + SELF_TEST_SH.encode()),
    ("shell: a byte that is not UTF-8", "not valid UTF-8 (0xff)", SELF_TEST_SH.encode() + b": \xff\n"),
    ("shell: text that is not ASCII, in UTF-8", None, SELF_TEST_SH.encode() + "# d\u00e9j\u00e0\n".encode()),
]
# R-58: (case, whether the check must fail, path from system_files, whether it may be executed, bytes)
SELF_TEST_PROGRAM, SELF_TEST_SOURCED = "usr/bin/ink-x", "etc/profile.d/ink-ssh.sh"
# the list itself, written a second time so that a line is added to it on purpose only
SELF_TEST_FIRST_LINES = {b"#!/bin/bash", b"#!/usr/bin/env python3", b"#!/usr/bin/python3", b"#!/usr/bin/python3 -I"}
FIRST_LINE_TESTS = [(f"listed: {f.decode()}", False, SELF_TEST_PROGRAM, True, f + b"\n:\n") for f in FIRST_LINES] + [
    ("the first line alone, with no line feed", False, SELF_TEST_PROGRAM, True, SH_FIRST_LINE),
    ("a program whose git mode is not executable", True, SELF_TEST_PROGRAM, False, b"echo x\n"),
    ("another file named after the shell", True, SELF_TEST_PROGRAM, True, b"#!/bin/bash /usr/bin/other\n:\n"),
    ("an option of the shell", True, SELF_TEST_PROGRAM, True, b"#!/bin/bash -i\n:\n"),
    ("a blank after the shell", True, SELF_TEST_PROGRAM, True, b"#!/bin/bash \n:\n"),
    ("a blank before the shell", True, SELF_TEST_PROGRAM, True, b"#! /bin/bash\n:\n"),
    ("the shell through env -S", True, SELF_TEST_PROGRAM, True, b"#!/usr/bin/env -S bash\n:\n"),
    ("the shell through env", True, SELF_TEST_PROGRAM, True, b"#!/usr/bin/env bash\n:\n"),
    ("another shell", True, SELF_TEST_PROGRAM, True, b"#!/bin/sh\n:\n"),
    ("a shell of another folder", True, SELF_TEST_PROGRAM, True, b"#!/tmp/bin/bash\n:\n"),
    ("python with a program to run", True, SELF_TEST_PROGRAM, True, b"#!/usr/bin/python3 -cimport os\n"),
    ("a listed line on the second line only", True, SELF_TEST_PROGRAM, True, b"\n#!/bin/bash\n:\n"),
    ("no first line at all", True, SELF_TEST_PROGRAM, True, b"echo x\n"),
    ("an empty program", True, SELF_TEST_PROGRAM, True, b""),
    ("a compiled program", True, SELF_TEST_PROGRAM, True, b"\x7fELF\2\1\1\0"),
    ("a listed file that is only sourced", False, SELF_TEST_SOURCED, False, b"# x\n:\n"),
    ("a sourced file that may be executed", True, SELF_TEST_SOURCED, True, b"# x\n:\n"),
    ("a sourced file that begins with #!", True, SELF_TEST_SOURCED, False, b"#!/bin/bash\n:\n"),
    ("a sourced file that is not listed", True, "etc/profile.d/other.sh", False, b"# x\n:\n"),
]
# R-59: (case, whether the check must fail, kind of text, text)
GB = "zh_CN.gb18030"
LOCALE_TESTS = [
    ("C for one command in a substitution", False, "shell", 'v=$(LC_ALL=C awk 1)'),
    ("C for one command in a condition", False, "shell", '    { x && [[ -n $(LC_ALL=C find "$L" 2>/dev/null) ]]; } 9>>f'),
    ("C at the start of a line, exported, by env, after another command", False, "shell",
     "LC_ALL=C\n  export LANG=C\nenv LC_ALL=C x\na; LC_CTYPE=C b && LC_ALL=C c | LC_ALL=C d"),
    ("UTF-8 locales, several at once", False, "shell", "LC_ALL=C.UTF-8 LANG=fr_FR.UTF-8 LC_TIME=en_US.utf8 x"),
    ("the word in small letters", False, "shell", "lang=$1; locale=x"),
    ("a plain assignment", True, "shell", f"LC_ALL={GB}"),
    ("LC_CTYPE", True, "shell", f"LC_CTYPE={GB}"),
    ("LANG", True, "shell", f"LANG={GB}"),
    ("one before a command", True, "shell", f"LC_ALL={GB} x"),
    ("the second of two", True, "shell", f"LC_ALL=C LANG={GB} x"),
    ("a locale of one byte a character", True, "shell", "LC_ALL=en_US"),
    ("a UTF-8 locale with a modifier", True, "shell", "LC_ALL=ca_ES.UTF-8@x"),
    ("another locale after C", True, "shell", "LC_ALL=C.gb18030"),
    ("C and a value", True, "shell", 'LC_ALL=C"$x"'),
    ("a value", True, "shell", "LC_ALL=$x"),
    ("an empty value", True, "shell", "LC_ALL= x"),
    ("a value continued on the next line", True, "shell", "LC_ALL=C\\\n.gb18030"),
    ("a value that is added", True, "shell", f"LC_ALL+={GB}"),
    ("export", True, "shell", f"export LC_ALL={GB}"),
    ("declare", True, "shell", f"declare -x LC_ALL={GB}"),
    ("a name reference to a variable named C", True, "shell", f"C={GB}\ndeclare -n LC_ALL=C"),
    ("the same, continued on the next line", True, "shell", f"C={GB}\ndeclare -n \\\nLC_ALL=C"),
    ("the same, after an escaped semicolon", True, "shell", f"C={GB}\ndeclare -n \\; LC_ALL=C"),
    ("env", True, "shell", f"env LC_ALL={GB} x"),
    ("env after its options", True, "shell", f"env -u X LC_ALL={GB} x"),
    ("read", True, "shell", "read -r LC_ALL <f"),
    ("printf -v", True, "shell", f"printf -v LC_ALL %s {GB}"),
    ("a loop", True, "shell", f"for LC_ALL in {GB}; do :; done"),
    ("a default that is assigned", True, "shell", f": ${{LC_ALL:={GB}}}"),
    ("a name in quotes", True, "shell", f"export L''C_ALL={GB}"),
    ("a name with a backslash", True, "shell", f"export LC\\_ALL={GB}"),
    ("a name continued on the next line", True, "shell", f"LC\\\n_ALL={GB}"),
    ("a name in pieces beside an accepted one", True, "shell", f"LC_ALL=C; export L''C_ALL={GB}"),
    ("arithmetic", True, "shell", "((LANG=C))"),
    ("the folder of the locales", True, "shell", "export LOCPATH=/tmp/x\nLC_ALL=C.UTF-8 x"),
    ("the folder of the converters", True, "shell", "export GCONV_PATH=/tmp/x"),
    ("the file every bash runs first", True, "shell", "export BASH_ENV=/tmp/x"),
    ("python: C, in the three forms", False, "python",
     'a = {**e, "LC_ALL": "C"}\nb = dict(e, LC_ALL="C.UTF-8")\nos.environ["LANG"] = "C"\n'),
    ("python: os.environ", True, "python", f'os.environ["LC_ALL"] = "{GB}"\n'),
    ("python: os.environ, C and more", True, "python", 'os.environ["LC_ALL"] = "C" + x\n'),
    ("python: os.environ, a value", True, "python", 'os.environ["LC_ALL"] = x\n'),
    ("python: os.environ.update", True, "python", f'os.environ.update({{"LC_ALL": "{GB}"}})\n'),
    ("python: os.environ.update by keyword", True, "python", f'os.environ.update(LC_ALL="{GB}")\n'),
    ("python: a keyword argument, C and more", True, "python", 'e = dict(e, LC_ALL="C" + x)\n'),
    ("python: os.putenv", True, "python", 'os.putenv("LC_ALL", "C")\n'),
    ("python: an env= argument", True, "python", f'run(a, env={{"LANG": "{GB}"}})\n'),
    ("python: a value in two strings", True, "python", 'e = {"LC_ALL": "C"\n     ".gb18030"}\n'),
    ("python: setlocale by a number", True, "python", f'locale.setlocale(0, "{GB}")\n'),
    ("python: a name in two strings", True, "python", f'os.environ["LC" "_ALL"] = "{GB}"\n'),
    ("python: a name by an escape", True, "python", f'os.environ["LC\\x5fALL"] = "{GB}"\n'),
    ("python: the same beside an accepted one", True, "python", f'e = {{"LC_ALL": "C", "LC\\x5fALL": "{GB}"}}\n'),
    ("python: the same beside an accepted one, in one string", True, "python",
     f"""s = '"LC_ALL": "C", "LC\\x5fALL": "{GB}"'\n"""),
    ("python: a text that cannot be parsed", True, "python", "def (\n"),
    ("python: the same in bytes", True, "python", f'os.environb[b"LC\\x5fALL"] = b"{GB}"\n'),
    ("python: a name in letters that look otherwise", True, "python", f'dict(e, \uff2c\uff23_ALL="{GB}")\n'),
]
# R-57, on a widget's command and on scripts/launch: (case, whether the check must fail on it, kind of text, text)
SELF_TEST_LAUNCH = """#!/bin/bash
case "${1:-}" in
    browser | terminal) ;;
    launcher) exec ~/.config/eww/scripts/dash toggle launcher ;;
    *) exit 1 ;;
esac
in_runtime true || exit 0
case "$1" in
    browser)  if command -v firefox >/dev/null; then exec setsid -f firefox; else exec setsid -f flatpak run org.mozilla.firefox; fi ;;
    terminal) exec setsid -f alacritty ;;
    settings) XDG_CURRENT_DESKTOP=GNOME exec setsid -f gnome-control-center ;;
esac
"""
START_WIDGET = '(defwidget app [label cmd] (button :onclick "eww close quick; ${cmd} &" label)) (defwindow w (app :cmd "thunar"))'
START_SELF_TESTS = [
    ("a program detached by &", False, "yuck", START_WIDGET),
    ("the same, not detached", True, "yuck", START_WIDGET.replace("${cmd} &", "${cmd}")),
    ("a program after its own &", True, "yuck", '(defwidget a [] (button :onclick "eww close quick & thunar" "x"))'),
    ("a program that the shell waits for", True, "yuck", '(defwidget a [] (button :onclick "thunar & wait" "x"))'),
    ("a program taken by exec", True, "yuck", '(defwidget a [] (button :onclick "exec thunar" "x"))'),
    ("a program by setsid -f", False, "yuck", '(defwidget a [] (button :onclick "setsid -f thunar" "x"))'),
    ("a program by setsid alone", True, "yuck", '(defwidget a [] (button :onclick "setsid thunar" "x"))'),
    ("a program in one branch of a choice", True, "yuck",
     '(defwidget a [b] (button :onclick {b ? "~/.config/eww/scripts/launch x" : "thunar"} "x"))'),
    ("a program through a parameter", True, "yuck",
     '(defwidget a [cmd] (button :onclick cmd "x")) (defwindow w (a :cmd "thunar"))'),
    ("a script through a parameter", False, "yuck",
     '(defwidget a [cmd] (button :onclick cmd "x")) (defwindow w (a :cmd "~/.config/eww/scripts/launch files"))'),
    ("a script of the session by its path", False, "yuck", '(defwidget a [] (button :onclick "~/.config/eww/scripts/launch x" "x"))'),
    ("a program by a path through the scripts' folder", True, "yuck",
     '(defwidget a [] (button :onclick "~/.config/eww/scripts/../../../../../usr/bin/alacritty" "x"))'),
    ("a program of a folder of the scripts' folder", True, "yuck",
     '(defwidget a [] (button :onclick "~/.config/eww/scripts/x/alacritty" "x"))'),
    ("a program of the home folder", True, "yuck", '(defwidget a [] (button :onclick "~/alacritty" "x"))'),
    ("a program that ends at once", False, "yuck", '(defwidget a [] (button :onclick "playerctl next; eww poll nt" "x"))'),
    ("launch as written", False, "launch", SELF_TEST_LAUNCH),
    ("an application in launch's place", True, "launch", SELF_TEST_LAUNCH.replace("exec setsid -f alacritty", "exec alacritty")),
    ("an application that launch waits for", True, "launch", SELF_TEST_LAUNCH.replace("exec setsid -f alacritty", "alacritty")),
    ("setsid without -f, which keeps the process", True, "launch",
     SELF_TEST_LAUNCH.replace("exec setsid -f alacritty", "exec setsid alacritty")),
    ("setsid that waits", True, "launch", SELF_TEST_LAUNCH.replace("setsid -f alacritty", "setsid -f -w alacritty")),
    ("an application by `command`, without -v", True, "launch", SELF_TEST_LAUNCH.replace("exec setsid -f alacritty", "command alacritty")),
    ("an application by `command -p`", True, "launch",
     SELF_TEST_LAUNCH.replace("exec setsid -f alacritty", "command -p alacritty")),
    ("an application in a subshell that launch waits for", True, "launch",
     SELF_TEST_LAUNCH.replace("exec setsid -f alacritty", "(alacritty)")),
    ("an application in a substitution", True, "launch",
     SELF_TEST_LAUNCH.replace("exec setsid -f alacritty", 'exec setsid -f echo "$(alacritty)"')),
    ("the fallback of the browser", True, "launch", SELF_TEST_LAUNCH.replace("exec setsid -f flatpak", "exec flatpak")),
    ("an application with a variable of its own", True, "launch",
     SELF_TEST_LAUNCH.replace("exec setsid -f gnome-control-center", "exec gnome-control-center")),
    ("an application before the refusal of R-54", True, "launch", SELF_TEST_LAUNCH.replace("in_runtime true || exit 0\n", "")),
]


# finding L-c of the re-check T-16: the verification of the allow lists on the running Python (py_declaration_problems),
# shown to fail on lists that hold what it must refuse: (case, module names, built-in names)
DECLARATION_SELF_TESTS = [
    ("a function that starts a program among the names of os", {**PY_MODULE_NAMES, "os": PY_MODULE_NAMES["os"] | {"system"}},
     PY_BUILTINS),
    ("a function that starts a program among the names of subprocess",
     {**PY_MODULE_NAMES, "subprocess": PY_MODULE_NAMES["subprocess"] | {"getoutput"}}, PY_BUILTINS),
    ("a module among the names of os", {**PY_MODULE_NAMES, "os": PY_MODULE_NAMES["os"] | {"path"}}, PY_BUILTINS),
    ("a private name among the names of tempfile",
     {**PY_MODULE_NAMES, "tempfile": PY_MODULE_NAMES["tempfile"] | {"_os"}}, PY_BUILTINS),
    ("a built-in that pages through a shell", PY_MODULE_NAMES, PY_BUILTINS | {"help"}),
    ("a built-in that reaches any attribute", PY_MODULE_NAMES, PY_BUILTINS | {"getattr"}),
]


def shell_self_test(kind, text):
    if kind in ("yuck", "yuck-exc"):
        exc = SELF_TEST_EXCEPTIONS if kind == "yuck-exc" else ()
        reasons, _, _ = yuck_shell_reasons(SELF_TEST_HEAD + text, SELF_TEST_SCRIPTS, exc)
        return reasons
    return launcher_script_problems(text, "apps")


def cmd_shell_commands(root, strict):
    for p in declaration_problems() + py_declaration_problems():
        err(p)
    if set(SELF_TEST_ALLOWED) != set(PY_PROGRAMS):
        err(f"self-tests: the allowed programs tried ({sorted(SELF_TEST_ALLOWED)}) are not the allow list PY_PROGRAMS "
            f"({sorted(PY_PROGRAMS)})")
    for case, must_fail, kind, text in SHELL_SELF_TESTS:
        try:
            got = shell_self_test(kind, text)
        except (YuckError, ExprError, RecursionError) as e:
            got = [f"{type(e).__name__}: {e}"]
        if bool(got) != must_fail:
            err(f"self-test {kind} '{case}': the check {'missed it' if must_fail else 'refused it'} "
                f"({'; '.join(got)})")
    for case, reason, text in PY_REASON_TESTS:
        got = launcher_script_problems(text, "apps")
        if not any(reason in p for p in got):
            err(f"self-test python '{case}': the check missed it (no reason holds {reason!r}: {'; '.join(got)})")
    for case, reason, data in SCRIPT_BYTE_TESTS:
        got = launcher_script_problems(data, "apps")
        if (not got) if reason else got:
            err(f"self-test bytes '{case}': the check {'missed it' if reason else 'refused it'} ({'; '.join(got)})")
        elif reason and not any(p.startswith("[R-56]") and reason in p for p in got):
            err(f"self-test bytes '{case}': the check missed it (no reason holds {reason!r}: {'; '.join(got)})")
    if set(FIRST_LINES) != SELF_TEST_FIRST_LINES:
        err(f"self-tests: the first lines tried ({sorted(SELF_TEST_FIRST_LINES)}) are not the list FIRST_LINES "
            f"({sorted(FIRST_LINES)})")
    for case, must_fail, rel, executable, data in FIRST_LINE_TESTS:
        got = first_line_problems(f"{SESSION_FILES}/{rel}", data, executable)
        if bool(got) != must_fail:
            err(f"self-test first line '{case}': the check {'missed it' if must_fail else 'refused it'} ({'; '.join(got)})")
    for case, must_fail, kind, text in LOCALE_TESTS:
        got = locale_problems(text, kind == "python")
        if bool(got) != must_fail:
            err(f"self-test locale '{case}': the check {'missed it' if must_fail else 'refused it'} ({'; '.join(got)})")
    for case, must_fail, kind, text in START_SELF_TESTS:
        got = launch_detach_problems(text) if kind == "launch" else \
            yuck_shell_reasons(SELF_TEST_HEAD + text, SELF_TEST_SCRIPTS, starts=True)[0]
        if bool(got) != must_fail or must_fail and not any("[R-57]" in p for p in got):
            err(f"self-test start '{case}': the check {'missed it' if must_fail else 'refused it'} ({'; '.join(got)})")
    for case, module_names, builtin_names in DECLARATION_SELF_TESTS:
        if not py_declaration_problems(module_names, builtin_names):
            err(f"self-test declaration '{case}': the verification of the allow lists missed it")
    if errors:
        finish("")
    session, problems = session_script_problems(root)
    for p in problems:
        err(p)
    scripts_dir = os.path.join(root, SCRIPTS_DIR)
    scripts = {f for f in os.listdir(scripts_dir) if os.path.isfile(os.path.join(scripts_dir, f))} \
        if os.path.isdir(scripts_dir) else set()
    try:
        reasons, notices, count = yuck_shell_reasons(read(root, EWW + "/eww.yuck"), scripts, EXCEPTIONS,
                                                     [tuple(p) for p in PENDING_T3], strict, real=True, starts=True)
    except (YuckError, ExprError, RecursionError) as e:
        reasons, notices, count = [f"eww.yuck: {e}"], [], 0
    for r in reasons:
        err(r)
    for s in LAUNCHER_SCRIPTS:
        if s not in scripts:
            err(f"scripts/{s}: [R-31] a script of the launcher is missing")
            continue
        with open(os.path.join(scripts_dir, s), "rb") as fh:
            data = fh.read()
        probs = launcher_script_problems(data, s)
        if s == "launch" and not script_byte_problems(data):
            probs += launch_detach_problems(data.decode("utf-8"))
        for p in probs:
            err(f"scripts/{s}: {p}")
    for n in notices:
        print(f"  PENDING (plan 0009 T-3, refused with --strict): {n}")
    print(f"  {STATED_LIMIT}")
    for limit in (OWN_PATH_LIMIT, SHELL_LIMIT, BYTES_LIMIT, FIRST_LINE_LIMIT, LOCALE_LIMIT, STARTS_LIMIT):
        print(f"  {limit}")
    tests = (SHELL_SELF_TESTS, PY_REASON_TESTS, SCRIPT_BYTE_TESTS, FIRST_LINE_TESTS, LOCALE_TESTS, START_SELF_TESTS,
             DECLARATION_SELF_TESTS)
    finish(f"{sum(map(len, tests))} self-test cases judged right; the {len(session)} scripts of the session have one "
           f"reading, a listed first line and no locale but C or UTF-8; none of the {count} commands of eww.yuck holds a "
           f"placeholder or reads more than the declared fields ({len(EXCEPTIONS)} commands of finding 0008 excepted"
           f"{f', {len(notices)} pending reasons for plan 0009 T-3' if notices else ''}), and the launcher's scripts "
           f"({', '.join(LAUNCHER_SCRIPTS)}) hand no value built at run time to a shell or to the window manager, start no "
           "input program, and the Python one does not start itself; no widget starts an application its time limit stops")


# ── 18. no shell arithmetic on another program's output that was not checked to be digits (feature 0009 R-46) ──
# Bash evaluates the value of a variable it meets in arithmetic ($((x)), ((x)), let, [[ x -eq y ]], an indexed array's
# subscript, ${x:offset}) as an arithmetic expression, and an expression can hold a subscript that runs a command
# (a[$(cmd)]): a field split from the window manager's output (an output name holding a space shifts the fields) must
# not reach it unchecked. The rule is narrow and fails loudly: a variable a session script uses in arithmetic is either
# assigned only from digits or from arithmetic in that script, or is checked by the one guard below, named with plain
# names and followed by `||`, after its last assignment from anything else and before its use, in the same function;
# anything the rule cannot follow (a positional parameter, a command substitution or an expansion inside arithmetic,
# an integer attribute, an assignment after a use, a here-document with arithmetic) is refused.
ARITH_GUARD = "digits_only"
# the guard, exactly (spaces aside): digits listed one by one, as a range can match other characters in some locales
ARITH_GUARD_TEXT = ("digits_only() { local v; for v; do case ${!v-} in ''|*[!0123456789]*) return 1 ;; esac; done; }")
# R-46 as replaced on 2026-12-11: a value that can be negative by its meaning (a coordinate: a screen left of or above
# the origin) is checked by a second guard, which accepts ASCII digits with at most one minus sign, in front; a size, a
# count, an index or a process number stays checked by the first. Refused: empty, a lone minus, a minus anywhere else
# (--5, 5-), any other character (+5, - 5, -0x1, a line break)
ARITH_SIGNED_GUARD = "signed_digits_only"
ARITH_SIGNED_TEXT = ("signed_digits_only() { local v; for v; do case ${!v-} in ''|-|?*-*|*[!-0123456789]*) return 1 ;; "
                     "esac; done; }")
ARITH_GUARDS = {ARITH_GUARD: ARITH_GUARD_TEXT, ARITH_SIGNED_GUARD: ARITH_SIGNED_TEXT}
ARITH_BUILTINS = {"SECONDS", "RANDOM", "LINENO", "EPOCHSECONDS"}
ARITH_CMP = {"-eq", "-ne", "-lt", "-le", "-gt", "-ge"}
SH_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class ShScan:
    """A shell script read for its arithmetic: words with their offsets, the operators between them, and every place
    the shell evaluates arithmetic. Single quotes, comments, double quotes, command substitutions (whose words are
    kept, at a depth of their own), parameter expansions and here-documents are followed; nothing else of the shell."""

    def __init__(self, text):
        self.text = text
        self.toks = []      # ("w", raw, start, depth) | ("op", op, start, depth)
        self.arith = []     # (start, expression text)
        self.probs = []
        self.heredocs = []  # pending here-document delimiters (word, strip tabs)
        self.scan(0, None, 0)

    def line(self, pos):
        return self.text.count("\n", 0, pos) + 1

    def match_close(self, i, open_, close):
        """The offset just after the `close` that ends a bracket opened before `i` (quotes followed)."""
        depth, t, n = 1, self.text, len(self.text)
        while i < n:
            c = t[i]
            if c == "\\":
                i += 2
                continue
            if c == "'":
                j = t.find("'", i + 1)
                i = n if j < 0 else j + 1
                continue
            if t.startswith(open_, i):
                depth += 1
                i += len(open_)
                continue
            if t.startswith(close, i):
                depth -= 1
                i += len(close)
                if depth == 0:
                    return i
                continue
            i += 1
        self.probs.append(f"line {self.line(i - 1)}: an unterminated {open_}")
        return n

    def param(self, i, depth):
        """A parameter expansion starting at `${` (offset i): its arithmetic parts recorded; returns its end."""
        end = self.match_close(i + 2, "{", "}")
        body = self.text[i + 2:end - 1]
        m = re.match(r"([!#]?)([A-Za-z_][A-Za-z0-9_]*)(\[([^]]*)\])?(.*)", body, re.S)
        if m:
            sub, rest = m.group(4), m.group(5)
            if sub is not None and sub not in ("@", "*"):
                self.arith.append((i, sub, m.group(2)))     # a subscript: arithmetic unless the array is associative
            mm = re.match(r":(?![-=?+])(.*)", rest, re.S)
            if mm and not m.group(1):
                self.arith.append((i, mm.group(1).replace(":", ","), None))   # ${x:offset:length}
        self.scan_inner(i + 2, end - 1, depth)
        return end

    def scan_inner(self, start, end, depth):
        """Command substitutions and arithmetic inside a span (a parameter expansion's operand)."""
        sub = ShScan.__new__(ShScan)
        sub.text, sub.toks, sub.arith, sub.probs, sub.heredocs = self.text[:end], [], [], [], []
        sub.scan(start, None, depth + 1)
        self.toks += sub.toks
        self.arith += sub.arith
        self.probs += sub.probs

    def scan(self, i, close, depth):
        t, n = self.text, len(self.text)
        word, wstart = None, 0
        cmd_start = True

        def flush():
            nonlocal word, cmd_start
            if word is not None:
                self.toks.append(("w", word, wstart, depth))
                # after a keyword (`if`, `elif`, `while`, `do`, ... and `for`) a `((` is still arithmetic
                cmd_start = word in SH_KEYWORDS or word in ("for", "time")
            word = None

        def add(s, at):
            nonlocal word, wstart
            if word is None:
                word, wstart = "", at
            word += s

        def op(o, at):
            nonlocal cmd_start
            self.toks.append(("op", o, at, depth))
            cmd_start = o in SH_SPLIT or o in ("{", "}")

        while i < n:
            c = t[i]
            if close == ")" and c == ")" and word is None or close == ")" and c == ")" and word is not None:
                flush()
                return i + 1
            if close == "`" and c == "`":
                flush()
                return i + 1
            if c in " \t":
                flush()
                i += 1
            elif c == "\n":
                flush()
                op("\n", i)
                i += 1
                if self.heredocs:
                    i = self.skip_heredocs(i)
            elif c == "#" and word is None:
                while i < n and t[i] != "\n":
                    i += 1
            elif t.startswith("\\\n", i):
                i += 2
            elif c == "\\":
                add(t[i:i + 2], i)
                i += 2
            elif c == "'":
                j = t.find("'", i + 1)
                j = n - 1 if j < 0 else j
                add(t[i:j + 1], i)
                i = j + 1
            elif c == '"':
                start = i
                i += 1
                while i < n and t[i] != '"':
                    if t[i] == "\\":
                        i += 2
                    elif t.startswith("$((", i):
                        i = self.arith_expansion(i)
                    elif t.startswith("$(", i):
                        i = self.scan(i + 2, ")", depth + 1)
                    elif t[i] == "`":
                        i = self.scan(i + 1, "`", depth + 1)
                    elif t.startswith("${", i):
                        i = self.param(i, depth)
                    elif t.startswith("$[", i):
                        i = self.arith_bracket(i)
                    else:
                        i += 1
                i += 1
                add(t[start:i], start)
            elif t.startswith("$((", i):
                start = i
                i = self.arith_expansion(i)
                add(t[start:i], start)
            elif t.startswith("$(", i):
                start = i
                i = self.scan(i + 2, ")", depth + 1)
                add("$(...)", start)
            elif c == "`":
                start = i
                i = self.scan(i + 1, "`", depth + 1)
                add("`...`", start)
            elif t.startswith("${", i):
                start = i
                i = self.param(i, depth)
                add(t[start:i], start)
            elif t.startswith("$[", i):
                start = i
                i = self.arith_bracket(i)
                add(t[start:i], start)
            elif t.startswith("((", i) and word is None and cmd_start:
                end = self.match_close(i + 2, "(", ")")
                if not t.startswith(")", end):
                    self.probs.append(f"line {self.line(i)}: (( without its ))")
                    return n
                expr = t[i + 2:end - 1]
                self.arith.append((i, expr, None))
                self.toks.append(("arith", expr, i, depth))
                cmd_start = False
                i = end + 1
            else:
                o = next((x for x in SH_OPS if t.startswith(x, i)), None)
                if o is None:
                    add(c, i)
                    i += 1
                    if word in ("{", "}") and (i >= n or t[i] in " \t\n;"):
                        w, word = word, None
                        op(w, i - 1)
                    continue
                flush()
                if o in ("<(", ">("):
                    i = self.scan(i + 2, ")", depth + 1)
                    continue
                if o in ("<<", "<<-"):
                    m = re.match(r"[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", t[i + len(o):])
                    if not m:
                        self.probs.append(f"line {self.line(i)}: a here-document whose delimiter the check cannot read")
                        return n
                    self.heredocs.append((m.group(2), o == "<<-", bool(m.group(1))))
                    i += len(o) + m.end()
                    continue
                op(o, i)
                i += len(o)
        flush()
        return n

    def skip_heredocs(self, i):
        t, n = self.text, len(self.text)
        while self.heredocs:
            delim, tabs, quoted = self.heredocs.pop(0)
            start = i
            while i < n:
                j = t.find("\n", i)
                j = n if j < 0 else j
                line = t[i:j]
                if (line.lstrip("\t") if tabs else line) == delim:
                    body = t[start:i]
                    if not quoted and ("$((" in body or "$[" in body or "${" in body):
                        self.probs.append(f"line {self.line(start)}: a here-document that expands values, which this "
                                          "check does not read")
                    i = j + 1
                    break
                i = j + 1
        return i

    def arith_expansion(self, i):
        end = self.match_close(i + 3, "(", ")")
        if not self.text.startswith(")", end):
            self.probs.append(f"line {self.line(i)}: $(( without its ))")
            return len(self.text)
        self.arith.append((i, self.text[i + 3:end - 1], None))
        return end + 1

    def arith_bracket(self, i):
        end = self.match_close(i + 2, "[", "]")
        self.arith.append((i, self.text[i + 2:end - 1], None))
        return end


def arith_names(expr):
    """(the variable names an arithmetic expression reads or sets, the names it sets, why it cannot be followed)."""
    why = []
    if "$(" in expr.replace("$((", "") or "`" in expr:
        why.append("a command substitution inside arithmetic")
    if re.search(r"\$(?:[0-9@*!?-]|\{[0-9@*])", expr):
        why.append("a positional or special parameter inside arithmetic")
    for m in re.finditer(r"\$\{([^}]*)\}", expr):
        if not re.fullmatch(r"#?[A-Za-z_][A-Za-z0-9_]*(?:\[[@*]\])?", m.group(1)):
            why.append(f"the expansion ${{{m.group(1)}}} inside arithmetic")
    stripped = re.sub(r"\$\{#[A-Za-z_][A-Za-z0-9_]*(?:\[[@*]\])?\}", "0", expr)     # a length is digits
    stripped = re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}", r"\1", stripped)
    stripped = re.sub(r"\$([A-Za-z_][A-Za-z0-9_]*)", r"\1", stripped)
    stripped = stripped.replace("$#", "0").replace("$$", "0")
    stripped = re.sub(r"(?<![A-Za-z0-9_])[0-9][A-Za-z0-9_#@]*", "0", stripped)       # numbers, 0x1F, 10#08
    names = [m.group(0) for m in SH_IDENT.finditer(stripped)]
    sets = [m.group(1) for m in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)\s*(?:[-+*/%&|^]|<<|>>)?=(?!=)", stripped)]
    sets += [m.group(1) for m in re.finditer(r"([A-Za-z_][A-Za-z0-9_]*)\s*(?:\+\+|--)", stripped)]
    sets += [m.group(1) for m in re.finditer(r"(?:\+\+|--)\s*([A-Za-z_][A-Za-z0-9_]*)", stripped)]
    return names, sets, why


def arith_internal_value(raw):
    """True when an assigned value is digits, an arithmetic expansion alone, or a builtin counter."""
    return bool(re.fullmatch(r"[0-9]+|\$\(\(.*\)\)|\$(?:\{)?(?:SECONDS|RANDOM|EPOCHSECONDS)(?:\})?|\$#", raw, re.S))


ARITH_ELEMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\[([^]]*)\]")


def arith_element(raw):
    """(array, subscript) when a word names one element of an array, as the target of an assignment (`a[i]=v`) or as
    the name given to unset, read, printf -v or a test's -v (quotes around the word removed): bash evaluates the
    subscript of an indexed array as arithmetic there. None otherwise, and for the subscripts @ and *."""
    w = raw[1:-1] if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"" else raw
    m = ARITH_ELEMENT.match(w)
    if not m or m.group(2) in ("@", "*") or (w[m.end():] and not re.match(r"\+?=", w[m.end():])):
        return None
    return m.group(1), m.group(2)


def sh_arith_problems(src):
    """Why a shell script of the session uses in arithmetic a value it read from another program unchecked (R-46)."""
    sc = ShScan(src)

    def element(w):
        """The subscript of an element named by the word `w`, recorded as arithmetic of its array (feature 0009 R-46:
        `a[$w]=1`, `unset 'a[$w]'` and `read 'a[$w]'` evaluate the subscript of an indexed array)."""
        e = arith_element(w[1])
        if e:
            sc.arith.append((w[2], e[1], e[0]))
        return e
    probs = [f"[R-46] {p}" for p in sc.probs]
    line = sc.line
    # the commands: words between separators, with the separator that ends each
    # (only the script's own commands: the words of a command substitution are not assignments of the script)
    cmds, cur, skip = [], [], False
    for tok in sc.toks:
        if tok[3]:
            continue
        if tok[0] == "op" and tok[1] in SH_SPLIT | {"{", "}"}:
            cmds.append((cur, tok[1], 0))
            cur, skip = [], False
        elif tok[0] == "op":
            skip = True         # a redirection: its target is not a word of the command
        elif skip:
            skip = False
        else:
            cur.append(tok)
    cmds.append((cur, "", 0))
    # function bodies: NAME ( ) { ... } or function NAME { ... }, by their offsets
    scopes = []          # (start, end)
    stack = []
    toks = sc.toks
    for k, tok in enumerate(toks):
        if tok[0] == "op" and tok[1] == "{" and tok[3] == 0:
            fn = (k >= 3 and toks[k - 1][:2] == ("op", ")") and toks[k - 2][:2] == ("op", "(")
                  and toks[k - 3][0] == "w") or (k >= 2 and toks[k - 1][0] == "w" and toks[k - 2][:2] == ("w", "function"))
            stack.append((fn, tok[2]))
        elif tok[0] == "op" and tok[1] == "}" and tok[3] == 0 and stack:
            fn, start = stack.pop()
            if fn:
                scopes.append((start, tok[2]))

    def scope_of(pos):
        inner = [sp for sp in scopes if sp[0] < pos < sp[1]]
        return min(inner, key=lambda sp: sp[1] - sp[0]) if inner else None

    ext, internal, guards, assoc = [], [], [], set()    # (name, pos)
    locals_ = {}        # function scope -> the names it declares local (another variable than the same name outside)
    flat = re.sub(r"\s+", " ", src)
    guard_defined = {g: re.sub(r"\s+", " ", t) in flat for g, t in ARITH_GUARDS.items()}
    compound = None     # the array whose compound assignment `a=( ... )` is being read: its `[i]=v` indexes
    for words, end_op, depth in cmds:
        ws = [w for w in words if w[0] == "w"]
        if compound is not None:
            for w in ws:
                m = re.match(r"\[([^]]*)\]\+?=", w[1])
                if m:
                    sc.arith.append((w[2], m.group(1), compound))
            if end_op != ")":
                continue
            compound = None
            continue
        if ws and end_op == "(":
            m = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)\+?=", ws[-1][1])
            if m:
                compound = m.group(1)
        if not ws or (end_op == "(" and len(ws) == 1 and compound is None):   # nothing, or a function's name
            continue
        k = 0
        while k < len(ws) and re.match(r"[A-Za-z_][A-Za-z0-9_]*(\[[^]]*\])?\+?=", ws[k][1]):
            name, value = re.match(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[[^]]*\])?\+?=(.*)", ws[k][1], re.S).groups()
            (internal if arith_internal_value(value) else ext).append((name, ws[k][2]))
            element(ws[k])
            k += 1
        while k < len(ws) and ws[k][1] in (SH_KEYWORDS | {"time"}) - {"[[", "]]"}:
            k += 1
        if k >= len(ws):
            continue
        prog, rest = ws[k][1], ws[k + 1:]
        if prog in ("local", "declare", "typeset", "readonly", "export"):
            if prog != "export" and scope_of(ws[k][2]) is not None:
                locals_.setdefault(scope_of(ws[k][2]), set()).update(
                    re.match(r"[A-Za-z_][A-Za-z0-9_]*", w[1]).group(0) for w in rest
                    if not w[1].startswith("-") and re.match(r"[A-Za-z_]", w[1]))
            for w in rest:
                if w[1].startswith("-"):
                    if "i" in w[1][1:]:
                        probs.append(f"[R-46] line {line(w[2])}: an integer attribute ({prog} {w[1]}): every "
                                     "assignment of that name is arithmetic")
                    if "A" in w[1][1:]:
                        assoc.update(x[1].split("=", 1)[0] for x in rest if not x[1].startswith("-"))
                    continue
                m = re.match(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[[^]]*\])?\+?=(.*)", w[1], re.S)
                if m:
                    (internal if arith_internal_value(m.group(2)) else ext).append((m.group(1), w[2]))
                    element(w)
        elif prog == "read":
            j = 0
            while j < len(rest) and rest[j][1].startswith("-"):
                if rest[j][1] in ("-a",):
                    if j + 1 < len(rest):
                        ext.append((rest[j + 1][1], rest[j + 1][2]))
                if rest[j][1] in ("-a", "-d", "-i", "-n", "-N", "-p", "-t", "-u"):
                    j += 1
                j += 1
            ext += [(w[1], w[2]) for w in rest[j:] if SH_IDENT.fullmatch(w[1])]
            for w in rest[j:]:
                e = element(w)
                if e:
                    ext.append((e[0], w[2]))
        elif prog == "unset":
            for w in rest:
                if not w[1].startswith("-"):
                    element(w)
        elif prog in ("mapfile", "readarray", "printf", "getopts", "select"):
            ext += [(w[1], w[2]) for w in rest if SH_IDENT.fullmatch(w[1])]
            if prog == "printf":
                for j, w in enumerate(rest[:-1]):
                    if w[1] == "-v" and element(rest[j + 1]):
                        ext.append((arith_element(rest[j + 1][1])[0], rest[j + 1][2]))
        elif prog == "for" and rest and SH_IDENT.fullmatch(rest[0][1]):
            items = [w[1] for w in rest[2:] if w[1] not in (";",)]
            # digits, or the indexes of an array ("${!a[@]}"), which are digits
            kind = internal if items and all(re.fullmatch(r'[0-9]+|"?\$\{![A-Za-z_][A-Za-z0-9_]*\[[@*]\]\}"?', x)
                                             for x in items) else ext
            kind.append((rest[0][1], rest[0][2]))
        elif prog == "let":
            for w in rest:
                sc.arith.append((w[2], w[1], None))
        elif prog in ARITH_GUARDS:
            if not guard_defined[prog]:
                probs.append(f"[R-46] line {line(ws[k][2])}: {prog} without its definition, exactly: "
                             f"{ARITH_GUARDS[prog]}")
            if end_op != "||":
                probs.append(f"[R-46] line {line(ws[k][2])}: {prog} whose answer nothing acts on (`|| ...`)")
            for w in rest:
                if SH_IDENT.fullmatch(w[1]):
                    guards.append((w[1], w[2]))
                else:
                    probs.append(f"[R-46] line {line(w[2])}: {prog} given {w[1]!r}, not a plain name")
        if prog == "[[":
            for j, w in enumerate(ws[k + 1:], k + 1):
                if w[1] in ARITH_CMP:
                    for x in (ws[j - 1], ws[j + 1] if j + 1 < len(ws) else None):
                        if x is not None:
                            sc.arith.append((x[2], x[1], None))
        if prog in ("[[", "test", "["):
            for j, w in enumerate(ws[k + 1:-1], k + 1):
                if w[1] == "-v":
                    element(ws[j + 1])
    for at, expr, array in sc.arith:
        names, sets, why = arith_names(expr)
        if array is not None and array in assoc:
            continue
        for w in why:
            probs.append(f"[R-46] line {line(at)}: {w}")
        internal += [(nm, at) for nm in sets]
    uses = []
    for at, expr, array in sc.arith:
        if array is not None and array in assoc:
            continue
        names, sets, _ = arith_names(expr)
        uses += [(nm, at) for nm in names]
    def same_variable(name, at, p):
        """Whether an assignment at p is of the variable `name` used at `at`: a name declared local in a function is
        another variable inside that function than outside it."""
        sp_use = next((sp for sp in sorted((sp for sp in scopes if sp[0] < at < sp[1]), key=lambda sp: sp[1] - sp[0])
                       if name in locals_.get(sp, ())), None)
        sp_def = next((sp for sp in sorted((sp for sp in scopes if sp[0] < p < sp[1]), key=lambda sp: sp[1] - sp[0])
                       if name in locals_.get(sp, ())), None)
        return sp_use == sp_def

    for name, at in sorted(set(uses), key=lambda u: u[1]):
        if name in ARITH_BUILTINS:
            continue
        sc_ = scope_of(at)
        e_all = [p for n2, p in ext if n2 == name and same_variable(name, at, p)]
        i_all = [p for n2, p in internal if n2 == name and same_variable(name, at, p)]
        if not e_all:
            if not i_all:
                probs.append(f"[R-46] line {line(at)}: {name} is used in arithmetic and assigned nowhere in the "
                             "script: the check cannot tell where its value comes from")
            continue
        if any(scope_of(p) != sc_ for p in e_all):
            probs.append(f"[R-46] line {line(at)}: {name} is used in arithmetic here and read from another program "
                         "in another function")
            continue
        events = sorted([(p, "ext") for p in e_all] + [(p, "guard") for n2, p in guards if n2 == name
                                                       and scope_of(p) == sc_ and same_variable(name, at, p)])
        before = [ev for ev in events if ev[0] < at]
        if not before or before[-1][1] != "guard":
            src_line = line(before[-1][0]) if before else line(e_all[0])
            probs.append(f"[R-46] line {line(at)}: {name} is used in arithmetic and was read from another program "
                         f"(line {src_line}) without {ARITH_GUARD} in between (or {ARITH_SIGNED_GUARD}, for a value that "
                         "can be negative)")
        elif any(p > at for p in e_all):
            probs.append(f"[R-46] line {line(at)}: {name} is used in arithmetic and assigned from another program "
                         "again after that use")
    return list(dict.fromkeys(probs))


ARITH_SELF_HEAD = ARITH_GUARD_TEXT + "\n"
ARITH_SIGNED_HEAD = ARITH_SIGNED_TEXT + "\n"
ARITH_SELF_TESTS = [
    ("fields of the window manager's output used unchecked", True,
     "read -r out w h < <(swaymsg -t get_outputs -r | jq -r '.[0] | \"\\(.name) \\(.rect.width) \\(.rect.height)\"')\n"
     "((h > w)) && echo portrait\n"),
    ("the same fields checked first", False,
     ARITH_SELF_HEAD + "read -r out w h < <(swaymsg -t get_outputs -r | jq -r '.[0].name')\n"
     "digits_only w h || exit 0\n((h > w)) && echo portrait\n"),
    ("checked without acting on the answer", True,
     ARITH_SELF_HEAD + "read -r w h <<<\"$x\"\ndigits_only w h\n((h > w))\n"),
    ("the guard given an expression", True,
     ARITH_SELF_HEAD + "read -r w <<<\"$x\"\ndigits_only 'a[$(id)]' w || exit\n((w > 1))\n"),
    ("the guard without its definition", True, "read -r w <<<\"$x\"\ndigits_only w || exit\n((w > 1))\n"),
    ("the guard defined otherwise", True,
     "digits_only() { return 0; }\nread -r w <<<\"$x\"\ndigits_only w || exit\n((w > 1))\n"),
    ("a command substitution in arithmetic", True, "x=1\n(( x > $(wc -l <f) ))\n"),
    ("a value read again after its check", True,
     ARITH_SELF_HEAD + "read -r w <<<\"$x\"\ndigits_only w || exit\nread -r w <<<\"$y\"\necho $((w + 1))\n"),
    ("a value assigned from a command", True, "w=$(swaymsg -t get_tree | jq .x)\necho $((w + 1))\n"),
    ("a value through another name", True, "read -r w <<<\"$x\"\nv=$w\necho $((v * 2))\n"),
    ("a value with a default", True, "read -r w <<<\"$x\"\nw=${w:-0}\n[[ $w -gt 3 ]] && echo big\n"),
    ("a comparison in [[ ]]", True, "read -r w <<<\"$x\"\n[[ $w -gt 3 ]] && echo big\n"),
    ("let", True, "read -r w <<<\"$x\"\nlet 'y = w + 1'\n"),
    ("an indexed array's subscript", True,
     "NAMES=(a b)\nidx=$(swaymsg -t get_inputs | jq .i)\necho \"${NAMES[$idx]}\"\n"),
    ("an associative array's key", False,
     "declare -A at\nwhile read -r o i; do at[$o]=$i; done < <(map)\necho \"${at[$name]}\"\n"),
    ("a substring offset", True, "read -r w <<<\"$x\"\necho \"${s:w}\"\n"),
    ("an integer attribute", True, "local -i n\nn=$(cat f)\n"),
    ("a positional parameter in arithmetic", True, "(( $1 > 2 ))\n"),
    ("a name assigned nowhere", True, "echo $((COLUMNS / 2))\n"),
    ("checked in another function", True,
     ARITH_SELF_HEAD + "read -r w <<<\"$x\"\nf() { echo $((w + 1)); }\n"),
    ("counters and digits", False,
     "n=1\nwhile ((n < 5)); do n=$((n + 1)); done\nstart=$SECONDS\n((SECONDS - start < 5))\n"
     "for ((i = 0; i < 3; i++)); do :; done\nk=${#a[@]}\n((${#a[@]}))\n"),
    ("arithmetic in a quoted here-document is not read", False, "cat <<'EOF'\n$((x + $(id)))\nEOF\n"),
    ("arithmetic in an unquoted here-document", True, "cat <<EOF\n$((x + 1))\nEOF\n"),
    ("a check in the same function", False,
     ARITH_SELF_HEAD + "f() {\n    local w\n    read -r w <<<\"$x\"\n    digits_only w || return\n"
     "    echo $((w + 1))\n}\n"),
    ("arithmetic after elif", True, "read -r w h <<<\"$x\"\nif false; then :; elif ((h > w)); then :; fi\n"),
    ("a C-style for loop up to a value read", True, "n=$(swaymsg -t get_outputs | jq length)\nfor ((i = 0; i < n; i++)); do :; done\n"),
    ("a read in a while condition", True, "while read -r w h; do ((h > w)) && echo; done < f\n"),
    ("a local counter of the same name", False,
     "f() { local n=1; while ((n < 3)); do n=$((n + 1)); done; }\nn=$(cat f)\necho \"$n\"\n"),
    ("a for loop over an array's indexes", False, "A=(a b)\nfor i in \"${!A[@]}\"; do echo \"${A[$i]}\"; done\n"),
    ("a fallback after the check", False,
     ARITH_SELF_HEAD + "read -r px <<<\"$x\"\nW=8\ndigits_only px || { px=$((W / 2)); }\necho $((px - 1))\n"),
    # the subscript of an indexed array's element is arithmetic wherever the element is named (plan 0009 T-8)
    ("an element assigned at a value read", True, "read -r w <<<\"$x\"\na[$w]=1\n"),
    ("an element assigned at a bare name read", True, "read -r w <<<\"$x\"\na[w]=1\n"),
    ("an element declared at a value read", True, "f() {\n    read -r w <<<\"$x\"\n    local a[$w]=1\n}\n"),
    ("an element unset at a value read", True, "read -r w <<<\"$x\"\nunset 'a[$w]'\n"),
    ("an element read into at a value read", True, "read -r w <<<\"$x\"\nread -r \"a[$w]\" <<<1\n"),
    ("an element given to printf -v at a value read", True, "read -r w <<<\"$x\"\nprintf -v \"a[$w]\" %s 1\n"),
    ("an element tested with -v at a value read", True, "read -r w <<<\"$x\"\n[[ -v a[$w] ]]\n"),
    ("an index of a compound assignment read", True, "read -r w <<<\"$x\"\na=([$w]=1 [2]=2)\n"),
    ("an element assigned once checked", False, ARITH_SELF_HEAD + "read -r w <<<\"$x\"\ndigits_only w || exit\na[$w]=1\n"),
    ("an associative array's element and keys", False,
     "declare -A m\nread -r w <<<\"$x\"\nm[$w]=1\nunset 'm[$w]'\nlocal -A n=([$w]=1)\n"),
    ("a whole array unset or assigned", False, "unset 'a[@]'\na=(x y)\nb=()\n"),
    # R-46 as replaced on 2026-12-11: a coordinate may be negative, and is checked by the second guard
    ("a coordinate checked by the signed guard", False,
     ARITH_SIGNED_HEAD + "read -r x y <<<\"$v\"\nsigned_digits_only x y || exit\necho $((x + y))\n"),
    ("both guards, each on its own values", False,
     ARITH_SELF_HEAD + ARITH_SIGNED_HEAD + "read -r x w <<<\"$v\"\nsigned_digits_only x || exit\n"
     "digits_only w || exit\necho $((x + w))\n"),
    ("the signed guard without its definition", True,
     "read -r x <<<\"$v\"\nsigned_digits_only x || exit\necho $((x + 1))\n"),
    ("the signed guard with a changed definition (a minus anywhere)", True,
     "signed_digits_only() { local v; for v; do case ${!v-} in ''|-|*[!-0123456789]*) return 1 ;; esac; done; }\n"
     "read -r x <<<\"$v\"\nsigned_digits_only x || exit\necho $((x + 1))\n"),
    ("the signed guard whose answer nothing acts on", True,
     ARITH_SIGNED_HEAD + "read -r x <<<\"$v\"\nsigned_digits_only x\necho $((x + 1))\n"),
    ("the signed guard given a subscript", True,
     ARITH_SIGNED_HEAD + "read -r x <<<\"$v\"\nsigned_digits_only 'a[$(id)]' x || exit\necho $((x + 1))\n"),
    ("the digits guard defined, the signed one used", True,
     ARITH_SELF_HEAD + "read -r x <<<\"$v\"\nsigned_digits_only x || exit\necho $((x + 1))\n"),
]
# what each guard accepts and refuses when it runs (bash): (guard, value, accepted)
ARITH_GUARD_RUNS = [(g, v, ok) for g, cases in (
    ("digits_only", [("0", True), ("42", True), ("007", True), ("-5", False), ("", False), ("5 ", False),
                     ("+5", False), ("0x1", False), ("1\n2", False), ("a[$(id)]", False), ("٣", False)]),
    ("signed_digits_only", [("0", True), ("42", True), ("-5", True), ("-0", True), ("-1920", True), ("--5", False),
                            ("-", False), ("5-", False), ("- 5", False), ("+5", False), ("-0x1", False),
                            ("1\n2", False), ("-1\n2", False), ("", False), (" -5", False), ("-5 ", False),
                            ("-a[$(id)]", False), ("-٣", False)]),
) for v, ok in cases]


def arith_guard_runs():
    """Run each guard, as defined in the check, in bash on each value of ARITH_GUARD_RUNS; the cases judged wrong."""
    wrong = []
    for g, v, ok in ARITH_GUARD_RUNS:
        r = subprocess.run(["bash", "--norc", "--noprofile", "-c", ARITH_GUARDS[g] + '\nx=$1\n' + g + " x", "_", v],
                           capture_output=True, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}, timeout=10)
        if (r.returncode == 0) != ok:
            wrong.append(f"{g} {'refused' if ok else 'accepted'} {v!r}")
    return wrong


def cmd_arithmetic(root):
    for case, must_fail, text in ARITH_SELF_TESTS:
        got = sh_arith_problems(text)
        if bool(got) != must_fail:
            err(f"self-test '{case}': the check {'missed it' if must_fail else 'refused it'} ({'; '.join(got)})")
    for w in arith_guard_runs():
        err(f"self-test of a guard run in bash: {w}")
    if errors:
        finish("")
    files = []
    for rel in session_scripts(root):
        path = os.path.join(root, rel)
        if not os.path.isfile(path):
            err(f"{rel}: [R-56] not a regular file: the check cannot read it")
            continue
        with open(path, "rb") as fh:
            data = fh.read()
        # a program whose first line is not listed is refused here too, not passed over as something else than a shell
        # script (R-58)
        probs = first_line_problems(rel, data, bool(os.stat(path).st_mode & 0o111))
        if first_line(data) == SH_FIRST_LINE:
            files.append(rel)
            probs += script_byte_problems(data) or sh_arith_problems(data.decode("utf-8"))
        for p in probs:
            err(f"{rel}: {p}")
    if not files:
        err(f"no shell script found under {SESSION_FILES}")
    print("  stated limit (feature 0009 R-46): the rule follows assignments, `read`, the guards and arithmetic by their "
          "place in each file; it does not follow a value across files or through the environment, and it does not "
          f"tell whether a value checked by {ARITH_SIGNED_GUARD} can be negative by its meaning (a coordinate); the files that "
          "are only sourced (SOURCED_FILES) are not judged")
    finish(f"{len(ARITH_SELF_TESTS)} self-test cases and {len(ARITH_GUARD_RUNS)} runs of the guards judged right; the "
           f"{len(files)} shell scripts of the session use in arithmetic no value of another program's output that "
           f"{ARITH_GUARD} or {ARITH_SIGNED_GUARD} did not check first")


# ── 17. the widget program is built by the image from a pinned source, never installed from a package repository ──
EWW_SCRIPT = "build_files/build-eww.sh"


def code_lines(text):
    """The lines of a shell script or Containerfile without comments, continued lines joined."""
    out = []
    for line in re.sub(r"\\\n", " ", text).splitlines():
        out.append(re.sub(r"(^|\s)#.*", "", line))
    return out


def build_sh_errors(text):
    """Reasons why build.sh would take the widget program from a package repository."""
    errs = []
    for line in code_lines(text):
        for m in re.finditer(r"(?<![\w./-])[\w.-]+/eww(?![\w.-])", line):
            errs.append(f"build.sh names the package repository {m.group(0)}: the widget program is built by the image")
        m = re.search(r"(?<![\w-])(?:dnf5?|yum|rpm-ostree)(?![\w-])(.*)", line)
        if m and re.search(r"(?<![\w-])install(?![\w-])", m.group(1)):
            for w in m.group(1).split():
                if re.fullmatch(r"eww(?:-[\w.-]*)?", w.strip("'\"")):
                    errs.append(f"build.sh installs the package {w}: the widget program is built by the image")
    return errs


def from_lines(text):
    """[(image, stage name or None)] of a Containerfile's FROM lines, in order."""
    out = []
    for line in code_lines(text):
        m = re.match(r"\s*FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?\s*$", line, re.I)
        if m:
            out.append((m.group(1), m.group(2)))
    return out


def containerfile_errors(text):
    """Reasons why the Containerfile would not build the widget program in its own stage on the image's base."""
    errs = []
    froms = from_lines(text)
    if not froms:
        return ["Containerfile: no FROM line"]
    base = froms[-1][0]
    stages = {name: image for image, name in froms if name}
    if stages.get("eww") != base:
        errs.append(f"Containerfile: no stage `eww` built FROM the image's own base ({base}), so the widget program "
                    "would not link against the libraries it runs with")
    for image, name in froms:
        if image != "scratch" and image != base and not re.search(r"@sha256:[0-9a-f]{64}$", image):
            errs.append(f"Containerfile: the stage {name or image} starts FROM {image}, not pinned by its digest")
    lines = code_lines(text)
    starts = [i for i, line in enumerate(lines) if re.match(r"\s*FROM\s", line, re.I)]
    eww_at = next((i for i in starts if re.search(r"\sAS\s+eww\s*$", lines[i], re.I)), None)
    if eww_at is not None:
        end = next((i for i in starts if i > eww_at), len(lines))
        if not any(re.search(r"\s/ctx/build-eww\.sh\s*$", line) for line in lines[eww_at:end] if "RUN" in line):
            errs.append("Containerfile: the stage `eww` does not run /ctx/build-eww.sh")
    if not any(re.match(r"\s*COPY\s+--from=eww\s", line) for line in lines[starts[-1]:]):
        errs.append("Containerfile: the image does not take the widget program from the stage `eww` (COPY --from=eww)")
    return errs


def eww_script_errors(text, patch_exists):
    """Reasons why build-eww.sh would build from something else than a pinned, checked and patched source."""
    errs = []
    lines = code_lines(text)
    code = "\n".join(lines)

    def assigned(name, pattern):
        values = re.findall(rf"^\s*{name}=(\S*)\s*$", code, re.M)
        if len(values) != 1 or not re.fullmatch(pattern, values[0]):
            errs.append(f"build-eww.sh: {name} must be assigned once, to {pattern} (found {values or 'nothing'})")
            return None
        return values[0]

    assigned("EWW_COMMIT", "[0-9a-f]{40}")
    assigned("EWW_ARCHIVE_SHA256", "[0-9a-f]{64}")
    patch = assigned("EWW_PATCH", r"/ctx/patches/[\w.-]+\.patch")
    if patch and not patch_exists(patch[len("/ctx/"):]):
        errs.append(f"build-eww.sh: the patch {patch} is not in build_files/patches/")
    late = assigned("EWW_ANSWER_PATCH", r"/ctx/patches/eww-late-answer\.patch")
    if late and not patch_exists(late[len("/ctx/"):]):
        errs.append(f"build-eww.sh: the patch {late} is not in build_files/patches/")

    def first(pattern):
        return next((i for i, line in enumerate(lines) if re.search(pattern, line)), None)

    fetch = first(r"(?<![\w-])curl\s.*/archive/\$\{?EWW_COMMIT\}?\.tar\.gz")
    check = first(r"\$\{?EWW_ARCHIVE_SHA256\}?.*\|\s*sha256sum\s+--check")
    extract = first(r"(?<![\w-])tar\s+-\w*x")
    apply = first(r"(?<![\w-])git\s.*\sapply\s.*\$\{?EWW_PATCH\}?")
    apply_late = first(r"(?<![\w-])git\s.*\sapply\s.*\$\{?EWW_ANSWER_PATCH\}?")
    build = first(r"(?<![\w-])cargo\s+build\s.*--(?:frozen|locked)(?![\w-])")
    for what, at in (("downloads the archive of $EWW_COMMIT", fetch), ("checks its SHA-256", check),
                     ("extracts it", extract), ("applies $EWW_PATCH with git apply", apply),
                     ("applies $EWW_ANSWER_PATCH with git apply", apply_late),
                     ("builds with cargo build --frozen or --locked", build)):
        if at is None:
            errs.append(f"build-eww.sh: no line that {what}")
    if None not in (fetch, check, extract, apply, apply_late, build) and not (
            fetch < check < extract < min(apply, apply_late) and max(apply, apply_late) < build):
        errs.append("build-eww.sh: download, digest check, extraction, patch and build are not in that order")
    if re.search(r"\|\s*(?:sudo\s+)?(?:ba|z|da)?sh(?![\w-])", code):
        errs.append("build-eww.sh: pipes something into a shell")
    if re.search(r"(?<![\w-])cargo\s+(?:build|fetch|install)(?!.*--(?:frozen|locked))", code):
        errs.append("build-eww.sh: a cargo command without --locked or --frozen")
    return errs


EWW_GOOD_SCRIPT = """EWW_COMMIT=0123456789abcdef0123456789abcdef01234567
EWW_ARCHIVE_SHA256=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
EWW_PATCH=/ctx/patches/p.patch
EWW_ANSWER_PATCH=/ctx/patches/eww-late-answer.patch
curl -fsSL -o "$w/e.tar.gz" "https://example.org/eww/archive/$EWW_COMMIT.tar.gz"
echo "$EWW_ARCHIVE_SHA256  $w/e.tar.gz" | sha256sum --check --strict
tar -xzf "$w/e.tar.gz" -C "$w"
git -C "$src" apply "$EWW_PATCH" "$EWW_ANSWER_PATCH"
cargo fetch --locked
cargo build --frozen --release
"""
EWW_GOOD_CONTAINERFILE = """FROM scratch AS ctx
FROM docker.io/library/rust:1@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef AS rust
FROM example.org/base:stable AS eww
RUN --mount=type=bind,from=ctx,source=/,target=/ctx \\
    /ctx/build-eww.sh
FROM example.org/base:stable
COPY --from=eww /out/ /
RUN /ctx/build.sh
"""
# (case, which rule, text, must fail)
EWW_SELF_TESTS = [
    ("the repository enabled", "build.sh", "COPRS=(\n    varlad/eww\n)\n", True),
    ("the package installed", "build.sh", "dnf5 install -y \\\n    jq \\\n    eww \\\n    mako\n", True),
    ("a package of the same family", "build.sh", "dnf5 -y install eww-wayland\n", True),
    ("named in a comment only", "build.sh", "# eww used to come from varlad/eww\ndnf5 install -y jq\n", False),
    ("a neighbour's name", "build.sh", "dnf5 install -y ewwii-tools jq\n", False),
    ("the good script", "script", EWW_GOOD_SCRIPT, False),
    ("a short commit", "script", EWW_GOOD_SCRIPT.replace("01234567\n", "\n", 1), True),
    ("no digest check", "script", EWW_GOOD_SCRIPT.replace("| sha256sum --check --strict", "> /dev/null"), True),
    ("the check after the extraction", "script", EWW_GOOD_SCRIPT.replace(
        'echo "$EWW_ARCHIVE_SHA256  $w/e.tar.gz" | sha256sum --check --strict\ntar -xzf "$w/e.tar.gz" -C "$w"\n',
        'tar -xzf "$w/e.tar.gz" -C "$w"\necho "$EWW_ARCHIVE_SHA256  $w/e.tar.gz" | sha256sum --check --strict\n'), True),
    ("no patch", "script", EWW_GOOD_SCRIPT.replace('git -C "$src" apply "$EWW_PATCH" "$EWW_ANSWER_PATCH"\n', ""), True),
    ("the late-answer patch not applied", "script", EWW_GOOD_SCRIPT.replace(' "$EWW_ANSWER_PATCH"', ""), True),
    ("an unlocked build", "script", EWW_GOOD_SCRIPT.replace("cargo build --frozen", "cargo build"), True),
    ("a script piped into a shell", "script", EWW_GOOD_SCRIPT + "curl -fsSL https://example.org/x | sh\n", True),
    ("the good Containerfile", "Containerfile", EWW_GOOD_CONTAINERFILE, False),
    ("the stage on another base", "Containerfile",
     EWW_GOOD_CONTAINERFILE.replace("example.org/base:stable AS eww", "example.org/other:1 AS eww"), True),
    ("an unpinned helper image", "Containerfile", EWW_GOOD_CONTAINERFILE.replace(
        "@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef", ""), True),
    ("the binary not copied", "Containerfile", EWW_GOOD_CONTAINERFILE.replace("COPY --from=eww /out/ /\n", ""), True),
]


def eww_rule(which, text, patch_exists):
    if which == "build.sh":
        return build_sh_errors(text)
    if which == "script":
        return eww_script_errors(text, patch_exists)
    return containerfile_errors(text)


def cmd_eww_build(root):
    for case, which, text, must_fail in EWW_SELF_TESTS:
        got = eww_rule(which, text, lambda rel: rel in ("patches/p.patch", "patches/eww-late-answer.patch"))
        if bool(got) != must_fail:
            err(f"self-test '{case}': the check {'missed it' if must_fail else 'refused it'} ({'; '.join(got)})")
    if errors:
        finish("")
    for e in build_sh_errors(read(root, "build_files/build.sh")):
        err(e)
    for e in containerfile_errors(read(root, "Containerfile")):
        err(e)
    if not os.path.isfile(os.path.join(root, EWW_SCRIPT)):
        err(f"{EWW_SCRIPT} is missing: nothing builds the widget program")
    else:
        for e in eww_script_errors(read(root, EWW_SCRIPT),
                                   lambda rel: os.path.isfile(os.path.join(root, "build_files", rel))):
            err(e)
    finish(f"{len(EWW_SELF_TESTS)} self-test cases judged right; the widget program comes from no package repository, "
           "and is built in its own stage on the image's base from a commit pinned by its full hash, a checked digest, "
           "the repository's patches and the source's lock file")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".")
    ap.add_argument("--base", default="main")
    ap.add_argument("--strict", action="store_true", help="the acceptance mode (shell-commands: nothing is pending)")
    ap.add_argument("check")
    ap.add_argument("args", nargs="*")
    a = ap.parse_args()
    root = os.path.abspath(a.root)
    if a.check == "colours":
        cmd_colours(root)
    elif a.check == "tokens":
        cmd_tokens(root)
    elif a.check == "yuck":
        cmd_yuck(root, a.base)
    elif a.check == "svg":
        cmd_svg(root)
    elif a.check == "sway":
        cmd_sway(root, a.base)
    elif a.check == "palette":
        cmd_palette(root)
    elif a.check == "copied":
        cmd_copied(root)
    elif a.check == "keys":
        cmd_keys(root)
    elif a.check == "commands":
        cmd_commands(root, a.base)
    elif a.check == "variables":
        cmd_variables(root)
    elif a.check == "shell-commands":
        cmd_shell_commands(root, a.strict)
    elif a.check == "eww-build":
        cmd_eww_build(root)
    elif a.check == "arithmetic":
        cmd_arithmetic(root)
    elif a.check == "game-pause":
        cmd_game_pause(root)
    elif a.check == "png-size":
        cmd_png_size(a.args[0], int(a.args[1]), int(a.args[2]))
    else:
        ap.error(f"unknown check {a.check}")


if __name__ == "__main__":
    main()
