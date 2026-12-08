"""Design tokens for the Sumi theme and their mapping onto Textual and Rich."""

from __future__ import annotations

from rich.style import Style
from textual.theme import Theme
from textual.widgets.text_area import TextAreaTheme


PALETTES: dict[str, dict[str, str]] = {
    "Paper": {
        "base": "#FBF8F1",
        "mantle": "#F2EDE2",
        "surface": "#E9E3D6",
        "overlay": "#DDD5C4",
        "cursor_line": "#F3EEE2",
        "text": "#33322E",
        "muted": "#6F6C64",
        "faint": "#ABA595",
        "accent": "#2F5FD0",
        "ok": "#2F7D32",
        "warn": "#A8650A",
        "error": "#C62828",
        "keyword": "#7B3FD6",
        "string": "#2F7D32",
        "callable": "#1C5FC9",
        "constant": "#B0560C",
        "guide": "#E4DDCD",
        "match": "#F6E7A8",
    },
    "Sumi": {
        "base": "#1F1F28",
        "mantle": "#1A1A22",
        "surface": "#2A2A37",
        "overlay": "#363646",
        "cursor_line": "#24242F",
        "text": "#DCD7BA",
        "muted": "#8A8980",
        "faint": "#54546D",
        "accent": "#7E9CD8",
        "ok": "#98BB6C",
        "warn": "#E6C384",
        "error": "#E46876",
        "keyword": "#957FB8",
        "string": "#98BB6C",
        "callable": "#7FB4CA",
        "constant": "#D27E99",
        "guide": "#33333F",
        "match": "#4A4535",
    },
    "Midnight": {
        "base": "#0B1020",
        "mantle": "#070B17",
        "surface": "#161D33",
        "overlay": "#232C4A",
        "cursor_line": "#10172B",
        "text": "#C8D3F5",
        "muted": "#828BB8",
        "faint": "#3B4261",
        "accent": "#86E1FC",
        "ok": "#C3E88D",
        "warn": "#FFC777",
        "error": "#FF757F",
        "keyword": "#C099FF",
        "string": "#C3E88D",
        "callable": "#82AAFF",
        "constant": "#FF966C",
        "guide": "#1C2440",
        "match": "#3A3A20",
    },
    "Ember": {
        "base": "#1C1512",
        "mantle": "#15100D",
        "surface": "#2A201B",
        "overlay": "#3C2F27",
        "cursor_line": "#231A16",
        "text": "#EBDBB2",
        "muted": "#A89984",
        "faint": "#5A4F47",
        "accent": "#FE8019",
        "ok": "#B8BB26",
        "warn": "#FABD2F",
        "error": "#FB4934",
        "keyword": "#FB4934",
        "string": "#B8BB26",
        "callable": "#FABD2F",
        "constant": "#D3869B",
        "guide": "#2E2520",
        "match": "#4A3A1A",
    },
    "Forest": {
        "base": "#1E2326",
        "mantle": "#181C1F",
        "surface": "#272E33",
        "overlay": "#374145",
        "cursor_line": "#232A2E",
        "text": "#D3C6AA",
        "muted": "#9DA9A0",
        "faint": "#4F585E",
        "accent": "#A7C080",
        "ok": "#A7C080",
        "warn": "#DBBC7F",
        "error": "#E67E80",
        "keyword": "#E67E80",
        "string": "#DBBC7F",
        "callable": "#83C092",
        "constant": "#D699B6",
        "guide": "#2B3337",
        "match": "#4A4530",
    },
    "Mono": {
        "base": "#111111",
        "mantle": "#0B0B0B",
        "surface": "#1C1C1C",
        "overlay": "#2C2C2C",
        "cursor_line": "#171717",
        "text": "#D6D6D6",
        "muted": "#8A8A8A",
        "faint": "#3D3D3D",
        "accent": "#FFCC00",
        "ok": "#B8E986",
        "warn": "#FFCC00",
        "error": "#FF5F5F",
        "keyword": "#FFFFFF",
        "string": "#A8A8A8",
        "callable": "#ECECEC",
        "constant": "#C4C4C4",
        "guide": "#222222",
        "match": "#3D3510",
    },
}
NOTES = {
    "Paper": "light, for daytime",
    "Sumi": "dark ink, soft blue",
    "Midnight": "deep navy, neon accents",
    "Ember": "warm dark, orange",
    "Forest": "green-grey, calm",
    "Mono": "almost no colour, one yellow",
}
DEFAULT_THEME = "Paper"
# rainbow brackets: one colour per nesting level
BRACKETS = {"light": ("#A8650A", "#8E3FC9", "#1C7C9C"), "dark": ("#E6C384", "#C792EA", "#7FB4CA")}


def is_dark(name: str) -> bool:
    return name != "Paper"


class C:
    """Colour tokens of the current theme. Everything visual reads from here at draw time."""

    name = DEFAULT_THEME
    dark = False
    glass = False  # leave the editor background unpainted so the terminal's blur shows
    brackets = BRACKETS["light"]
    base = PALETTES[DEFAULT_THEME]["base"]
    mantle = PALETTES[DEFAULT_THEME]["mantle"]
    surface = PALETTES[DEFAULT_THEME]["surface"]
    overlay = PALETTES[DEFAULT_THEME]["overlay"]
    cursor_line = PALETTES[DEFAULT_THEME]["cursor_line"]
    text = PALETTES[DEFAULT_THEME]["text"]
    muted = PALETTES[DEFAULT_THEME]["muted"]
    faint = PALETTES[DEFAULT_THEME]["faint"]
    accent = PALETTES[DEFAULT_THEME]["accent"]
    ok = PALETTES[DEFAULT_THEME]["ok"]
    warn = PALETTES[DEFAULT_THEME]["warn"]
    error = PALETTES[DEFAULT_THEME]["error"]
    keyword = PALETTES[DEFAULT_THEME]["keyword"]
    string = PALETTES[DEFAULT_THEME]["string"]
    callable = PALETTES[DEFAULT_THEME]["callable"]
    constant = PALETTES[DEFAULT_THEME]["constant"]
    guide = PALETTES[DEFAULT_THEME]["guide"]
    match = PALETTES[DEFAULT_THEME]["match"]


def mix(a: str, b: str, t: float) -> str:
    """The colour t of the way from a to b."""
    pa = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    pb = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(pa, pb, strict=True))


def heat_shades() -> list[str]:
    return [C.overlay, *(mix(C.overlay, C.accent, t) for t in (0.3, 0.55, 0.8)), C.accent]


def ansi(n: int) -> str:
    """The theme's version of terminal colour n (0-15), as Windows Terminal shows it."""
    base = [
        C.surface if C.dark else C.text,
        C.error,
        C.ok,
        C.warn,
        C.callable,
        C.keyword,
        C.accent,
        C.muted if C.dark else C.overlay,
    ]
    colour = base[n % 8]
    return mix(colour, C.text, 0.2) if n >= 8 else colour


def apply(name: str) -> str:
    """Make `name` the current palette (unknown names fall back to the default)."""
    if name not in PALETTES:
        name = DEFAULT_THEME
    for token, value in PALETTES[name].items():
        setattr(C, token, value)
    C.name = name
    C.dark = is_dark(name)
    C.brackets = BRACKETS["dark" if C.dark else "light"]
    return name


# Glyphs present in Geist Mono (bundled) and Cascadia Mono (Windows default).
class G:
    run = "▶"
    dot = "●"
    sep = "·"
    cross = "×"
    spinner = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    ok = "✓"
    fail = "✗"
    chevron = "›"


def theme_id(name: str) -> str:
    return "pypraxis-" + name.lower()


def app_theme() -> Theme:
    return Theme(
        name=theme_id(C.name),
        primary=C.accent,
        secondary=C.callable,
        accent=C.accent,
        warning=C.warn,
        error=C.error,
        success=C.ok,
        foreground=C.text,
        background=C.base,
        surface=C.mantle,
        panel=C.surface,
        dark=C.dark,
        variables={
            "block-cursor-background": C.overlay,
            "block-cursor-foreground": C.text,
            "block-cursor-text-style": "bold",
            "block-hover-background": C.surface,
            "input-cursor-background": C.accent,
            "input-cursor-foreground": C.base,
            "input-selection-background": C.overlay,
            "scrollbar": C.surface,
            "scrollbar-hover": C.overlay,
            "scrollbar-active": C.accent,
            "scrollbar-background": C.base,
            "scrollbar-background-hover": C.base,
            "scrollbar-background-active": C.base,
            "scrollbar-corner-color": C.base,
            "footer-key-foreground": C.text,
            "footer-description-foreground": C.muted,
            "border": C.overlay,
            "border-blurred": C.surface,
            **{"c-" + t.replace("_", "-"): getattr(C, t) for t in PALETTES[C.name]},
        },
    )


def _style(color: str, **kwargs: bool) -> Style:
    return Style(color=color, **kwargs)


KEYWORDS = (
    "keyword",
    "keyword.function",
    "keyword.return",
    "keyword.operator",
    "include",
    "conditional",
    "repeat",
    "exception",
    "operator.keyword",
)
CALLABLES = (
    "function",
    "function.call",
    "method",
    "method.call",
    "function.builtin",
    "type",
    "type.builtin",
    "class",
    "constructor",
    "decorator",
)


def _syntax(italic: bool) -> dict[str, Style]:
    syntax: dict[str, Style] = {}
    for name in KEYWORDS:
        syntax[name] = Style(color=C.keyword, italic=italic)
    for name in ("string", "string.documentation", "escape", "string.special"):
        syntax[name] = _style(C.string)
    for name in CALLABLES:
        syntax[name] = _style(C.callable)
    for name in ("number", "float", "boolean", "constant.builtin", "constant"):
        syntax[name] = _style(C.constant)
    syntax["comment"] = Style(color=C.muted, italic=True)
    for i, colour in enumerate(C.brackets):
        syntax[f"pypraxis.bracket{i}"] = Style(color=colour)
    syntax["pypraxis.match"] = Style(bgcolor=C.match)
    syntax["pypraxis.match.current"] = Style(bgcolor=C.warn, color=C.base)
    return syntax


def editor_theme(italic: bool = True) -> TextAreaTheme:
    bg = "default" if C.glass else C.base
    return TextAreaTheme(
        name=theme_id(C.name),
        base_style=Style(color=C.text, bgcolor=bg),
        gutter_style=Style(color=C.faint, bgcolor=bg),
        cursor_style=Style(color=C.base, bgcolor=C.accent),
        cursor_line_style=Style(bgcolor=C.cursor_line),
        cursor_line_gutter_style=Style(color=C.muted, bgcolor=C.cursor_line),
        bracket_matching_style=Style(bgcolor=C.overlay, bold=True),
        selection_style=Style(bgcolor=C.overlay),
        syntax_styles=_syntax(italic),
    )
