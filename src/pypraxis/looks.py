"""Pure helpers behind the editor's visual effects: rainbow brackets, the block you're in,
colour chips for rich styles and the lines changed since the last commit."""

from __future__ import annotations

import difflib
import re
from functools import lru_cache

from .editor_text import code_part, indent_of

OPEN, CLOSE = "([{", ")]}"


def bracket_depths(lines: list[str], upto: int) -> dict[int, list[tuple[int, int]]]:
    """row -> [(column, nesting depth)] for every bracket outside strings and comments,
    counted from the top of the file so depth is right however far you scrolled."""
    out: dict[int, list[tuple[int, int]]] = {}
    depth = 0
    triple: str | None = None
    for row in range(min(upto + 1, len(lines))):
        line = lines[row]
        found: list[tuple[int, int]] = []
        quote: str | None = None
        i = 0
        n = len(line)
        while i < n:
            ch = line[i]
            if triple:
                if line.startswith(triple, i):
                    i += 3
                    triple = None
                    continue
            elif quote:
                if ch == "\\":
                    i += 2
                    continue
                if ch == quote:
                    quote = None
            elif ch in "\"'":
                if line.startswith(ch * 3, i):
                    triple = ch * 3
                    i += 3
                    continue
                quote = ch
            elif ch == "#":
                break
            elif ch in OPEN:
                found.append((i, depth))
                depth += 1
            elif ch in CLOSE:
                depth = max(0, depth - 1)
                found.append((i, depth))
            i += 1
        if found:
            out[row] = found
    return out


def enclosing_blocks(lines: list[str], row: int) -> list[int]:
    """Header rows (`def`, `class`, `if` …) of the blocks containing `row`, outermost first."""
    if not lines or row >= len(lines):
        return []
    # a blank line belongs to the next code line's block
    probe = row
    while probe < len(lines) and not lines[probe].strip():
        probe += 1
    if probe >= len(lines):
        return []
    level = indent_of(lines[probe])
    headers = []
    for r in range(probe - 1, -1, -1):
        line = lines[r]
        if not line.strip():
            continue
        ind = indent_of(line)
        if ind < level and code_part(line).rstrip().endswith(":"):
            headers.append(r)
            level = ind
            if level == 0:
                break
        elif ind < level:
            level = ind
    return headers[::-1]


STRING_RE = re.compile(r"""(?:[rRbBuUfF]{0,2})("[^"\\]*(?:\\.[^"\\]*)*"|'[^'\\]*(?:\\.[^'\\]*)*')""")
WORD_RE = re.compile(r"#[0-9a-fA-F]{6}\b|[a-z_]+[0-9]*(?:\([0-9, ]+\))?")
NOT_COLOURS = {"default", "none", "on", "not", "bold", "italic", "dim", "underline", "reverse", "blink"}


@lru_cache(maxsize=512)
def _parse(word: str) -> str | None:
    if word in NOT_COLOURS or len(word) < 3:
        return None
    try:
        from rich.color import Color

        color = Color.parse(word)
    except Exception:
        return None
    if color.is_default:
        return None
    if color.number is not None and color.number < 16:
        return f"ansi:{color.number}"  # shown with the theme's own red, green …
    return color.get_truecolor().hex


def colour_spans(line: str) -> list[tuple[int, int, str]]:
    """(start, end, "#rrggbb" or "ansi:N") for colour names inside strings: "bold red", "[blue]", "#ff8800"."""
    out = []
    for m in STRING_RE.finditer(line):
        body_start = m.start(1) + 1
        body = m.group(1)[1:-1]
        for w in WORD_RE.finditer(body):
            hex_ = _parse(w.group(0).lower())
            if hex_:
                out.append((body_start + w.start(), body_start + w.end(), hex_))
    return out


def readable_on(hex_: str) -> str:
    """Black or white, whichever reads better on this background."""
    r, g, b = (int(hex_[i : i + 2], 16) for i in (1, 3, 5))
    return "#000000" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "#FFFFFF"


def line_changes(old: str, new: str) -> dict[int, str]:
    """row of `new` -> "add" | "change" | "delete" (a line was removed just above)."""
    a, b = old.splitlines(), new.splitlines()
    marks: dict[int, str] = {}
    for tag, _i1, _i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "insert":
            marks.update(dict.fromkeys(range(j1, j2), "add"))
        elif tag == "replace":
            marks.update(dict.fromkeys(range(j1, j2), "change"))
        elif tag == "delete":
            marks.setdefault(min(j1, max(0, len(b) - 1)), "delete")
    return marks
