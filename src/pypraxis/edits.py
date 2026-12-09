"""Small text transformations behind the editor's typing helpers. Pure functions, no widgets."""

from __future__ import annotations

INDENT = 4
OPENERS = {"(": ")", "[": "]", "{": "}"}
CLOSERS = set(OPENERS.values())

# Surround with: (label, header, placeholder to select, lines added after the block)
BLOCKS: list[tuple[str, str, str, list[str]]] = [
    ("if", "if condition:", "condition", []),
    ("for", "for item in items:", "item in items", []),
    ("while", "while condition:", "condition", []),
    ("try", "try:", "", ["except Exception as error:", f"{' ' * INDENT}print(error)"]),
    ("def", "def name():", "name", []),
    ("with", 'with open("file.txt") as file:', '"file.txt"', []),
]


def _depth_and_quote(text: str) -> tuple[int, str | None]:
    """Bracket depth and the open quote (if any) at the end of ``text``, comments ignored."""
    depth, quote = 0, None
    for ch in text:
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            break
        elif ch in OPENERS:
            depth += 1
        elif ch in CLOSERS:
            depth -= 1
    return depth, quote


def expression_end(line: str, col: int) -> int | None:
    """Where the expression starting at ``col`` ends, for wrapping it in a call.

    ``print|"hello"`` -> after the closing quote. Stops at a top-level closer, at ``:`` or a
    comment; at a comma only when the cursor is already inside brackets (``f(len|x, 2)``).
    None when there is nothing to wrap.
    """
    rest = line[col:]
    if not rest.strip() or rest[0].isspace() or rest[0] in CLOSERS or rest[0] in ",:#=.":
        return None
    inside, _ = _depth_and_quote(line[:col])
    depth, quote, end = 0, None, len(line)
    i = col
    while i < len(line):
        ch = line[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch in OPENERS:
            depth += 1
        elif ch in CLOSERS:
            if depth == 0:
                end = i
                break
            depth -= 1
        elif depth == 0 and (ch in ":#" or (ch == "," and inside > 0)):
            end = i
            break
        elif depth == 0 and ch == "=" and line[i + 1 : i + 2] != "=" and line[i - 1 : i] not in "=!<>":
            end = i  # print|x = 3 is an assignment, not something to wrap
            break
        i += 1
    if quote:  # unfinished string: leave it alone
        return None
    while end > col and line[end - 1] == " ":
        end -= 1
    return end if end > col else None


def string_start(line: str, col: int) -> int | None:
    """Index of the opening quote when ``col`` is inside a one-line string, else None."""
    quote, start = None, None
    for i, ch in enumerate(line[:col]):
        if quote:
            if ch == quote and line[i - 1 : i] != "\\":
                quote = None
        elif ch in "\"'":
            quote, start = ch, i
        elif ch == "#":
            return None
    return start if quote else None


def needs_f_prefix(line: str, quote_at: int) -> bool:
    """True when the string opening at ``quote_at`` is a plain string (not f, b or already formatted)."""
    prefix = ""
    i = quote_at - 1
    while i >= 0 and line[i].isalpha():
        prefix = line[i] + prefix
        i -= 1
    if len(prefix) > 2 or (prefix and (i >= 0 and (line[i].isalnum() or line[i] == "_"))):
        return False  # part of a name, not a string prefix
    return not any(c in prefix.lower() for c in "fbt")


def indent_rows(lines: list[str], by: int) -> list[str]:
    """Shift non-blank lines right by ``by`` spaces (or left when negative, never past column 0)."""
    out = []
    for line in lines:
        if not line.strip():
            out.append(line)
        elif by >= 0:
            out.append(" " * by + line)
        else:
            out.append(line[min(-by, len(line) - len(line.lstrip(" "))) :])
    return out


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def reindent_paste(text: str, target: int) -> str:
    """Re-indent pasted code so its outermost lines start at column ``target``.

    The first line is inserted at the cursor (which is already at ``target``), so it loses its
    own leading spaces; the others keep their shape relative to each other.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n").expandtabs(INDENT)
    lines = text.split("\n")
    if len(lines) < 2:
        return text
    first, rest = lines[0], lines[1:]
    body = [line for line in rest if line.strip()]
    if not body:
        return text
    if first[:1] == " " or not first.strip():
        base = min(_indent_of(line) for line in [first, *body] if line.strip())
    else:  # copied from the middle of a line: guess the first line's depth from the rest
        base = min(_indent_of(line) for line in body)
        if first.rstrip().endswith(":"):
            base = max(0, base - INDENT)
    first_extra = max(0, _indent_of(first) - base) if first[:1] == " " else 0
    out = [" " * first_extra + first.lstrip(" ")]
    for line in rest:
        if not line.strip():
            out.append("")
        else:
            out.append(" " * (target + max(0, _indent_of(line) - base)) + line.lstrip(" "))
    return "\n".join(out)


def surround(lines: list[str], header: str, after: list[str]) -> tuple[list[str], int]:
    """Put ``lines`` under ``header`` (at their current indent) and indent them one level.

    Returns the new lines and the column where the header starts.
    """
    code = [line for line in lines if line.strip()]
    at = min((_indent_of(line) for line in code), default=0)
    pad = " " * at
    body = indent_rows(lines, INDENT) if code else [pad + " " * INDENT + "pass"]
    return [pad + header, *body, *(pad + extra for extra in after)], at
