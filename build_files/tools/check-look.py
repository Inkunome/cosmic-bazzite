#!/usr/bin/env python3
"""Static checks of the Pixel Guild look (docs/specs/0001-pixel-guild-look.md, "Acceptance"), driven by check-look.sh.

Nothing here renders anything: the checks read the files. Each subcommand prints what it checked and exits 1 with the
reasons on failure.

  check-look.py --root DIR colours            no colour literal in eww.scss / eww.yuck, no radius, no gap/clip-path/...
  check-look.py --root DIR tokens             _tokens.scss holds exactly the spec's table
  check-look.py --root DIR yuck --base REF    eww.yuck: balanced, widgets defined and used, windows kept, icons resolved
  check-look.py --root DIR svg                every icon on its grid, whole coordinates, token colours only
  check-look.py --root DIR sway --base REF    bindings identical to REF, no blur, square corners, no layer effects
  check-look.py --root DIR palette            no old palette value left under etc/skel/.config
  check-look.py --root DIR copied             colours copied into sway, mako, fuzzel, swaylock, the terminal, zellij
  check-look.py --root DIR keys               every key of swaylock, mako, fuzzel and the sway look section is known
  check-look.py --root DIR commands --base REF  the :on... commands of eww.yuck are the same as REF's, apart from the
                                              changes listed in COMMAND_CHANGES
  check-look.py --root DIR variables          every name read by an eww.yuck expression is defined
  check-look.py --root DIR device-fields      no :on... command of eww.yuck takes more from an audio device than its
                                              id or default flag (a self-test runs first)
  check-look.py --root DIR eww-build          the widget program comes from no package repository: built in its own
                                              stage from a pinned commit, a checked digest, the patch, --locked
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
    with open(os.path.join(root, rel), encoding="utf-8") as f:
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


def cmd_sway(root, base):
    cur = read(root, SWAY)
    old = git_show(root, base, SWAY)
    a, b = binding_lines(old), binding_lines(cur)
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


# ── 15. no audio device name or description in a command of eww.yuck ──
# Audio device names and descriptions are chosen by whichever program created the device, and eww runs a command
# attribute with /bin/sh -c: a device may reach a command only through its id or its default flag (a number, a boolean).
# A device source is any defpoll, deflisten or defvar one of whose strings runs pactl, wpctl, pw-dump, pw-cli or the
# audio script (with any argument). The rule is exact: from a source variable a command may read only
# VAR.sinks[INDEX].id or .default (or .sources), and from a device element (a for variable over a source variable or
# over its sinks or sources list, or a parameter holding one) only ELEMENT.id or ELEMENT.default; any other read of a
# source (the value itself, another field, a longer path, an index by a string or a computed key, a function of it, a
# string built from it and passed on) fails.
# Limit: a variable that a script fills only with `eww update` is invisible to this check, so no script may push audio
# device data into eww that way.
DEVICE_SAFE_FIELDS = {"id", "default"}
DEVICE_LISTS = {"sinks", "sources"}
# a string of a variable's definition that runs one of these makes the variable a device source
DEVICE_TOOLS = re.compile(r"(?<![\w.-])(?:pactl|wpctl|pw-dump|pw-cli)(?![\w-])|(?<![\w.-])audio(?![\w./-])")
# the variable the sound panel really uses: the check refuses to run without one (it would see no device)
DEVICE_COMMAND = "scripts/audio devices"
# what a read of a device source holds, after its path: the source variable itself, one of its device lists, a device
# element, an id or default flag (the only thing a command may take), or anything else
D_SOURCE, D_LIST, D_DEVICE, D_SAFE, D_OPAQUE = "source", "list", "device", "safe", "opaque"
INDEX = None  # a path step that indexes by a computed value (a number, a variable), not by a string literal


def device_advance(state, path):
    """The state reached from `state` by the accessors of `path` (exact: one step out of the grammar is opaque)."""
    for step in path:
        if state == D_SOURCE and step in DEVICE_LISTS:
            state = D_LIST
        elif state == D_LIST and step is INDEX:
            state = D_DEVICE
        elif state == D_DEVICE and step in DEVICE_SAFE_FIELDS:
            state = D_SAFE
        else:
            return D_OPAQUE
    return state


def device_element(state):
    """What a for variable holds when it iterates a value in `state`."""
    return D_DEVICE if state in (D_SOURCE, D_LIST) else D_OPAQUE


def scan_index(text, i):
    """text[i] is '['; return the index of the matching ']' (strings inside are skipped)."""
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
    raise ExprError("'[' never closed")


def expr_refs(text):
    """(name, path) for every variable a simplexpr reads, its ${...} interpolations included. path lists the accessors
    after the name: a field name, the key of an index by a string literal, or INDEX for any other index."""
    out = []
    i = 0
    while i < len(text):
        c = text[i]
        if c in "\"'`":
            j = i + 1
            while j < len(text) and text[j] != c:
                if text[j] == "\\":
                    j += 2
                    continue
                if text.startswith("${", j):
                    k = scan_expr(text, j + 1)
                    out += expr_refs(text[j + 2:k])
                    j = k + 1
                    continue
                j += 1
            if j >= len(text):
                raise ExprError("unterminated string")
            i = j + 1
        elif c.isdigit():
            i += len(re.match(r"\d+(\.\d+)?", text[i:]).group(0))
        elif c.isalpha() or c == "_":
            name = re.match(r"[A-Za-z_][A-Za-z0-9_]*", text[i:]).group(0)
            i += len(name)
            if text[i:].lstrip().startswith("("):
                continue  # a function: its arguments are read by the loop
            path = []
            while True:
                m = re.match(r"\s*\??\.\s*([A-Za-z_][A-Za-z0-9_-]*)", text[i:])
                if m:
                    path.append(m.group(1))
                    i += m.end()
                    continue
                m = re.match(r"\s*\[", text[i:])
                if m:
                    start = i + m.end() - 1
                    end = scan_index(text, start)
                    inner = text[start + 1:end].strip()
                    lit = re.fullmatch(r"(['\"`])([^'\"`$\\]*)\1", inner)
                    path.append(lit.group(2) if lit else INDEX)
                    out += expr_refs(inner)
                    i = end + 1
                    continue
                break
            if name not in LITERAL_SYMS:
                out.append((name, path))
        else:
            i += 1
    return out


def value_refs(tok):
    """The (name, path) reads of an attribute value: an expression, a string's ${...}, or a bare name."""
    if is_form(tok):
        return []
    kind, text = tok[0], tok[1]
    if kind == "expr":
        return expr_refs(text)
    if kind == "str":
        out = []
        i = 0
        while (i := text.find("${", i)) >= 0:
            k = scan_expr(text, i + 1)
            out += expr_refs(text[i + 2:k])
            i = k + 1
        return out
    if kind == "sym" and not text.startswith(":") and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", text) \
            and text not in LITERAL_SYMS:
        return [(text, [])]
    return []


def device_reads(tok, taint):
    """(name, path, states) for every read of a value that takes from a device source; `taint` maps a name to the
    states it may hold, and `states` are the ones the read reaches after its path."""
    return [(n, p, {device_advance(s, p) for s in taint[n]}) for n, p in value_refs(tok) if n in taint]


def device_carried(tok, taint):
    """The states a value built from `tok` carries (to a parameter, or to a for variable before iteration): everything
    its device reads reach, except an id or a default flag, which is harmless wherever it goes."""
    return {s for _, _, states in device_reads(tok, taint) for s in states} - {D_SAFE}


def device_field_errors(src):
    """(errors, number of commands checked, number of commands reading a device) for one eww.yuck source."""
    errs = []
    forms = [f for f in parse(src) if is_form(f)]
    sources = set()
    real = False
    for f in forms:
        if head(f) in ("defvar", "defpoll", "deflisten") and len(f[1]) > 1:
            strings = [x[1] for x in f[1][2:] if not is_form(x) and x[0] == "str"]
            if any(DEVICE_TOOLS.search(s) for s in strings):
                sources.add(f[1][1][1])
            real = real or any(DEVICE_COMMAND in s for s in strings)
    if not real:
        return [f"no variable is filled by '{DEVICE_COMMAND}': this check would see no device"], 0, 0
    scopes = [(head(f), f[1][1][1], f) for f in forms if head(f) in ("defwidget", "defwindow")]
    widgets = {name: {p.lstrip("?") for p in params} for name, (params, _) in defs(forms, "defwidget").items()}
    tainted_params = {name: {} for name in widgets}

    def add(taint, name, states):
        """Add `states` to what `name` may hold; True when that grew."""
        new = states - taint.get(name, set())
        if new:
            taint.setdefault(name, set()).update(new)
        return bool(new)

    def scope_taint(kind, name, f):
        # a parameter of the same name hides a global; a for variable adds to what its name may hold in the whole scope
        # (wider than eww's own scoping, so it can only add failures, never hide a read)
        hidden = widgets.get(name, set()) if kind == "defwidget" else set()
        t = {s: {D_SOURCE} for s in sources - hidden}
        for p, states in tainted_params.get(name, {}).items():
            add(t, p, states)
        grew = True
        while grew:
            grew = False
            for w in walk(f):
                items = w[1]
                if head(w) == "for" and len(items) >= 4 and items[1][0] == "sym":
                    states = {device_element(s) for s in device_carried(items[3], t)}
                    grew = add(t, items[1][1], states) or grew
        return t

    changed = True
    while changed:
        changed = False
        for kind, name, f in scopes:
            t = scope_taint(kind, name, f)
            for w in walk(f):
                callee = head(w)
                if callee in widgets:
                    for k, v in kwargs(w).items():
                        if v is not None:
                            changed = add(tainted_params[callee], k, device_carried(v, t)) or changed
    commands = reading = 0
    for kind, name, f in scopes:
        t = scope_taint(kind, name, f)
        for w in walk(f):
            items = w[1]
            for i, x in enumerate(items[:-1]):
                if is_form(x) or x[0] != "sym" or not re.fullmatch(r":on[a-z]+", x[1]):
                    continue
                v = items[i + 1]
                commands += 1
                reads = device_reads(v, t)
                if reads:
                    reading += 1
                for n, p, states in reads:
                    if states == {D_SAFE}:
                        continue
                    what = n + "".join("[]" if s is INDEX else "." + s for s in p)
                    errs.append(f"eww.yuck:{line_of(src, w[2])}: {x[1]} in {name} substitutes {what}, which takes "
                                f"from an audio device more than its id or default flag: a command may read only "
                                f"ELEMENT.id, ELEMENT.default, or VAR.sinks/sources[INDEX].id/default")
    return errs, commands, reading


DEVICE_SELF_TEST_HEAD = '(defpoll adev :interval "2s" "~/.config/eww/scripts/audio devices")\n'
# (case, eww.yuck body, whether the check must fail on it)
DEVICE_SELF_TESTS = [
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
    ("a name that is not a device", '(defwidget a [] (box (for ws in workspaces '
     '(button :onclick "swaymsg workspace ${ws.name}" "y"))))', False),
    ("the global spelled out", '(defwidget a [] (button :onclick "x ${adev.sinks[0].id} ${adev.sources[1].default}" '
     '"y"))', False),
    ("a list through a parameter, its id", '(defwidget b [items] (button :onclick "x ${items[0].id}" "y")) '
     '(defwindow w (b :items {adev.sinks}))', False),
    ("a raw pactl poll, its id", '(defpoll raw :interval "2s" "pactl -f json list sinks") '
     '(defwidget a [] (box (for d in raw (button :onclick "x ${d.id}" "y"))))', False),
]


def cmd_device_fields(root):
    for case, body, must_fail in DEVICE_SELF_TESTS:
        try:
            got, _, _ = device_field_errors(DEVICE_SELF_TEST_HEAD + body)
        except (YuckError, ExprError) as e:
            got = [str(e)]
        if bool(got) != must_fail:
            err(f"self-test '{case}': the check {'missed it' if must_fail else 'refused it'} ({'; '.join(got)})")
    if errors:
        finish("")
    src = read(root, EWW + "/eww.yuck")
    try:
        errs, commands, reading = device_field_errors(src)
    except (YuckError, ExprError) as e:
        errs, commands, reading = [f"eww.yuck: {e}"], 0, 0
    for e in errs:
        err(e)
    finish(f"{len(DEVICE_SELF_TESTS)} self-test cases judged right; none of the {commands} :on... commands of eww.yuck "
           f"takes more from an audio device than its id or default flag ({reading} read a device source)")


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

    def first(pattern):
        return next((i for i, line in enumerate(lines) if re.search(pattern, line)), None)

    fetch = first(r"(?<![\w-])curl\s.*/archive/\$\{?EWW_COMMIT\}?\.tar\.gz")
    check = first(r"\$\{?EWW_ARCHIVE_SHA256\}?.*\|\s*sha256sum\s+--check")
    extract = first(r"(?<![\w-])tar\s+-\w*x")
    apply = first(r"(?<![\w-])git\s.*\sapply\s.*\$\{?EWW_PATCH\}?")
    build = first(r"(?<![\w-])cargo\s+build\s.*--(?:frozen|locked)(?![\w-])")
    for what, at in (("downloads the archive of $EWW_COMMIT", fetch), ("checks its SHA-256", check),
                     ("extracts it", extract), ("applies $EWW_PATCH with git apply", apply),
                     ("builds with cargo build --frozen or --locked", build)):
        if at is None:
            errs.append(f"build-eww.sh: no line that {what}")
    if None not in (fetch, check, extract, apply, build) and not fetch < check < extract < apply < build:
        errs.append("build-eww.sh: download, digest check, extraction, patch and build are not in that order")
    if re.search(r"\|\s*(?:sudo\s+)?(?:ba|z|da)?sh(?![\w-])", code):
        errs.append("build-eww.sh: pipes something into a shell")
    if re.search(r"(?<![\w-])cargo\s+(?:build|fetch|install)(?!.*--(?:frozen|locked))", code):
        errs.append("build-eww.sh: a cargo command without --locked or --frozen")
    return errs


EWW_GOOD_SCRIPT = """EWW_COMMIT=0123456789abcdef0123456789abcdef01234567
EWW_ARCHIVE_SHA256=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
EWW_PATCH=/ctx/patches/p.patch
curl -fsSL -o "$w/e.tar.gz" "https://example.org/eww/archive/$EWW_COMMIT.tar.gz"
echo "$EWW_ARCHIVE_SHA256  $w/e.tar.gz" | sha256sum --check --strict
tar -xzf "$w/e.tar.gz" -C "$w"
git -C "$src" apply "$EWW_PATCH"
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
    ("no patch", "script", EWW_GOOD_SCRIPT.replace('git -C "$src" apply "$EWW_PATCH"\n', ""), True),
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
        got = eww_rule(which, text, lambda rel: rel == "patches/p.patch")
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
           "the repository's patch and the source's lock file")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=".")
    ap.add_argument("--base", default="main")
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
    elif a.check == "device-fields":
        cmd_device_fields(root)
    elif a.check == "eww-build":
        cmd_eww_build(root)
    elif a.check == "png-size":
        cmd_png_size(a.args[0], int(a.args[1]), int(a.args[2]))
    else:
        ap.error(f"unknown check {a.check}")


if __name__ == "__main__":
    main()
