"""The code editor: Textual's TextArea with Python-aware editing and fast highlighting."""

from __future__ import annotations

import keyword
import re

from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.binding import Binding
from textual.document._document_navigator import DocumentNavigator
from textual.geometry import Size
from textual.message import Message
from textual.strip import Strip
from textual.widgets import TextArea
from textual.widgets.text_area import Selection

from . import learn
from .edits import BLOCKS, expression_end, indent_rows, needs_f_prefix, reindent_paste, string_start, surround
from .editor_text import indent_of
from .folding import FoldedDocument, block_end
from .lint import Diagnostic
from .looks import bracket_depths, colour_spans, enclosing_blocks, line_changes, readable_on
from .theme import C, G, ansi, editor_theme, mix, theme_id

# visual effects, each can be switched off from Ctrl+K > Effects
EFFECTS = {
    "rainbow": "Rainbow brackets",
    "scope": "Current block glow",
    "sticky": "Sticky header",
    "lens": "Problems at the end of the line",
    "chips": "Colour chips for rich",
    "gitmarks": "Changed-line marks",
    "scrollmap": "Map in the scrollbar",
    "italic": "Italic keywords",
}

PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
CLOSERS = {")", "]", "}"}
DEDENT_RE = re.compile(r"^\s*(return|pass|break|continue|raise)\b")
WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*$")
INDENT = 4


def _paint(strip: Strip, x0: int, x1: int, style: Style) -> Strip:
    """Add `style` to the cells x0..x1 (clipped to the strip), keeping the text."""
    x0, x1 = max(0, x0), min(strip.cell_length, x1)
    if x1 <= x0:
        return strip
    middle = Strip([Segment(seg.text, (seg.style or Style()) + style) for seg in strip.crop(x0, x1)])
    return Strip.join([strip.crop(0, x0), middle, strip.crop(x1)])


def _put(strip: Strip, x: int, text: str, style: Style) -> Strip:
    """Draw `text` at x whatever is there, keeping the background."""
    if x < 0 or x + len(text) > strip.cell_length:
        return strip
    under = list(strip.crop(x, x + 1))
    base = under[0].style if under and under[0].style else Style()
    return Strip.join(
        [strip.crop(0, x), Strip([Segment(text, base + style)], len(text)), strip.crop(x + len(text))]
    )


def _overlay(strip: Strip, x: int, text: str, style: Style) -> Strip:
    """Draw `text` over blank cells at x, keeping their background (selection, cursor line)."""
    width = len(text)
    if x < 0 or x + width > strip.cell_length:
        return strip
    middle = list(strip.crop(x, x + width))
    if "".join(seg.text for seg in middle).strip():
        return strip
    base = middle[0].style if middle and middle[0].style else Style()
    return Strip.join([strip.crop(0, x), Strip([Segment(text, base + style)], width), strip.crop(x + width)])


class CodeEditor(TextArea):
    """TextArea plus auto-indent, bracket pairs, comment toggle, diagnostics markers
    and highlighting limited to the visible window (keeps typing fast in long files)."""

    BINDINGS = [
        Binding("ctrl+slash,ctrl+underscore", "toggle_comment", "Comment", show=False),
        Binding("shift+tab", "dedent", "Dedent", show=False),
        Binding("ctrl+d", "duplicate_line", "Duplicate line", show=False),
        Binding("ctrl+a", "select_all", "Select all", show=False),
        Binding("ctrl+shift+k", "delete_line", "Delete lines", show=False),
        Binding("alt+up", "move_lines(-1)", "Move up", show=False),
        Binding("alt+down", "move_lines(1)", "Move down", show=False),
        Binding("f9", "toggle_fold", "Fold", show=False),
    ]

    # set before TextArea.__init__ loads the first document
    folds: dict[int, int] = {}  # fold header row -> last hidden row
    matches: list[tuple[int, int, int]] = []  # find results: (row, start, end)
    effects: dict[str, bool] = {}  # replaced per instance in __init__
    focus_mode = False
    git_base: str | None = None
    changes: dict[int, str] = {}
    _edits = 0
    _scope_cache = None
    _bracket_cache = None
    _map_cache = None
    match_index = -1

    class Typed(Message):
        """A printable character was inserted (drives completion)."""

        def __init__(self, editor: CodeEditor, char: str) -> None:
            super().__init__()
            self.editor = editor
            self.char = char

    class MarkerClicked(Message):
        """The problem dot beside a line number was clicked."""

        def __init__(self, row: int) -> None:
            super().__init__()
            self.row = row

    class PopupKey(Message):
        """A navigation key pressed while a popup is open."""

        def __init__(self, key: str) -> None:
            super().__init__()
            self.key = key

    def __init__(self, text: str = "", **kwargs) -> None:
        # The language is attached after the first paint (see enable_highlighting): preparing
        # the tree-sitter query is the slowest part of startup.
        super().__init__(
            text,
            language=None,
            soft_wrap=False,
            tab_behavior="indent",
            show_line_numbers=True,
            **kwargs,
        )
        self.effects: dict[str, bool] = dict.fromkeys(EFFECTS, True)
        self.focus_mode = False  # F11: dim everything outside the block you're in
        self.git_base: str | None = None  # the file as in the last commit
        self.changes: dict[int, str] = {}
        self._edits = 0
        self._scope_cache: tuple[tuple[int, int], tuple[int, int] | None, list[int]] | None = None
        self._bracket_cache: tuple[int, dict[int, list[tuple[int, int]]]] | None = None
        self._map_cache: tuple[tuple, dict[int, str]] | None = None
        self.restyle()
        self.cursor_blink = False
        self.indent_width = INDENT
        self.diagnostics: dict[int, Diagnostic] = {}
        self.error_line: int | None = None  # 0-based line of the last run's error
        self.trace_line: int | None = None  # 0-based line shown by "Watch it run"
        self.popup_open = False
        self._skipping = False  # moving the cursor over folded lines on purpose
        self._stops: list[tuple[int, str]] = []  # snippet stops still to visit
        self._stop_anchor: tuple[int, int] | None = None

    # ── rendering ────────────────────────────────────────────────────────────

    @property
    def gutter_width(self) -> int:
        # one extra column on the left for the diagnostic marker
        return super().gutter_width + 1 if self.show_line_numbers else 0

    def render_line(self, y: int) -> Strip:
        strip = super().render_line(y)
        if not self.show_line_numbers:
            return strip
        info = self.wrapped_document._offset_to_line_info
        offset = y + int(self.scroll_offset.y)
        if offset >= len(info):
            return self._scrollmap(strip, y)
        row = info[offset][0]
        fx = self.effects
        if fx.get("sticky") and y == 0 and offset > 0:
            sticky = self._sticky(row, strip.cell_length)
            if sticky is not None:
                return self._scrollmap(sticky, y)
        strip = self._decorate(strip, row)
        if fx.get("chips"):
            strip = self._chips(strip, row)
        if fx.get("lens") and row in self.diagnostics and row not in self.folds:
            strip = self._lens(strip, row)
        if self.focus_mode:
            scope = self._scope()
            if scope is not None and not (scope[0] <= row <= scope[1]):
                strip = _paint(
                    strip, self.gutter_width, strip.cell_length, Style(color=C.faint, italic=False)
                )
        if fx.get("gitmarks") and row in self.changes:
            kind = self.changes[row]
            colour = {"add": C.ok, "change": C.warn}.get(kind, C.error)
            strip = _put(strip, self.gutter_width - 1, "▁" if kind == "delete" else "▎", Style(color=colour))
        strip = self._scrollmap(strip, y)
        marker = None
        bg = "default" if C.glass else C.base
        glyph = G.dot
        if row == self.trace_line:
            marker = Style(color=C.accent, bgcolor=bg)
            glyph = G.run
        elif row == self.error_line:
            marker = Style(color=C.error, bgcolor=bg)
        elif row in self.diagnostics:
            diag = self.diagnostics[row]
            marker = Style(color=C.error if diag.error else C.warn, bgcolor=bg)
        elif row in self.folds:
            marker, glyph = Style(color=C.accent, bgcolor=bg), "▸"
        elif row == self.cursor_location[0] and block_end(self.document.lines, row) is not None:
            marker, glyph = Style(color=C.faint, bgcolor=bg), "▾"
        if marker is None:
            return strip
        rest = strip.crop(1, strip.cell_length)
        return Strip.join([Strip([Segment(glyph, marker)], 1), rest])

    # ── effects ──────────────────────────────────────────────────────────────

    def _scope(self) -> tuple[int, int] | None:
        """(header row, last row) of the innermost block around the cursor."""
        return self._scope_info()[0]

    def _scope_info(self) -> tuple[tuple[int, int] | None, list[int]]:
        key = (self.cursor_location[0], self._edits)
        if self._scope_cache is None or self._scope_cache[0] != key:
            lines = self.document.lines
            headers = enclosing_blocks(lines, key[0])
            scope = None
            if headers:
                end = block_end(lines, headers[-1])
                if end is not None:
                    scope = (headers[-1], end)
            self._scope_cache = (key, scope, headers)
        return self._scope_cache[1], self._scope_cache[2]

    def _sticky(self, top_row: int, width: int) -> Strip | None:
        """Names of the blocks the top line sits in, pinned over the first row."""
        headers = [h for h in enclosing_blocks(self.document.lines, top_row) if h < top_row]
        if not headers:
            return None
        bg = mix(C.base, C.accent, 0.12)
        segs = [Segment(" " * self.gutter_width, Style(bgcolor=bg))]
        used = self.gutter_width
        for i, h in enumerate(headers[-3:]):
            text = self.document[h].strip().rstrip(":")
            if len(text) > 44:
                text = text[:43] + "…"
            word, _, rest = text.partition(" ")
            parts = [
                (word + " ", Style(color=C.keyword, bgcolor=bg, italic=True)),
                (rest, Style(color=C.text, bgcolor=bg)),
            ]
            if i:
                parts.insert(0, ("  ›  ", Style(color=C.faint, bgcolor=bg)))
            for t, st in parts:
                t = t[: max(0, width - used)]
                if t:
                    segs.append(Segment(t, st))
                    used += len(t)
        if used < width:
            segs.append(
                Segment(
                    " " * (width - used), Style(bgcolor=bg, underline=True, color=mix(C.base, C.accent, 0.35))
                )
            )
        return Strip(segs, width)

    def _chips(self, strip: Strip, row: int) -> Strip:
        """Colour words inside strings ("red", "[bold blue]", "#ff8800") painted in their colour."""
        line = self.document[row]
        if '"' not in line and "'" not in line:
            return strip
        left = self.gutter_width - int(self.scroll_offset.x)
        for start, end, colour in colour_spans(line):
            hex_ = ansi(int(colour[5:])) if colour.startswith("ansi:") else colour
            style = Style(bgcolor=hex_, color=readable_on(hex_), italic=False)
            x0 = max(left + start, self.gutter_width)
            strip = _paint(strip, x0, left + end, style)
        return strip

    def _lens(self, strip: Strip, row: int) -> Strip:
        """The ruff message, dimmed, after the end of the line."""
        diag = self.diagnostics[row]
        x = self.gutter_width - int(self.scroll_offset.x) + len(self.document[row]) + 3
        room = strip.cell_length - x - 2
        if room < 12:
            return strip
        text = f"{G.dot} {diag.message}"
        if len(text) > room:
            text = text[: room - 1] + "…"
        return _overlay(strip, x, text, Style(color=C.error if diag.error else C.warn, italic=True, dim=True))

    def _scrollmap(self, strip: Strip, y: int) -> Strip:
        """Problems and find results as marks in the rightmost column, like a tiny map."""
        if not self.effects.get("scrollmap"):
            return strip
        height = self.scrollable_content_region.height
        total = max(1, self.document.line_count)
        key = (total, height, id(self.diagnostics), len(self.matches), self._edits, C.name)
        if self._map_cache is None or self._map_cache[0] != key:
            marks: dict[int, str] = {}
            if total > height:  # nothing to map when the whole file fits
                for r, _s, _e in self.matches:
                    marks[min(height - 1, r * height // total)] = C.accent
                for r, d in self.diagnostics.items():
                    marks[min(height - 1, r * height // total)] = C.error if d.error else C.warn
            self._map_cache = (key, marks)
        colour = self._map_cache[1].get(y)
        if colour is None:
            return strip
        return _put(strip, strip.cell_length - 1, "▐", Style(color=colour))

    def _map_click(self, event: events.MouseDown) -> bool:
        """A click on a scrollbar-map mark jumps to the problem or match it stands for."""
        if not self.effects.get("scrollmap") or self._map_cache is None or event.button != 1:
            return False
        if event.x != self.scrollable_content_region.width - 1 or event.y not in self._map_cache[1]:
            return False
        height = self.scrollable_content_region.height
        total = max(1, self.document.line_count)
        rows = sorted({*self.diagnostics, *(r for r, _s, _e in self.matches)})
        hit = [r for r in rows if min(height - 1, r * height // total) == event.y]
        row = hit[0] if hit else event.y * total // height
        self.move_cursor((row, 0), center=True)
        return True

    def set_git_base(self, text: str | None) -> None:
        self.git_base = text
        self.update_changes()

    def update_changes(self) -> None:
        changes = line_changes(self.git_base, self.text) if self.git_base is not None else {}
        if changes != self.changes:
            self.changes = changes
            self.refresh()

    def restyle(self) -> None:
        """Pick up the current palette (after a theme change)."""
        self.register_theme(editor_theme(self.effects.get("italic", True)))
        self.theme = theme_id(C.name)
        self._line_cache.clear()
        if self.is_mounted:
            self._build_highlight_map()
            self.refresh()

    def _decorate(self, strip: Strip, row: int) -> Strip:
        """Indent guides in leading spaces, and a '⋯ n lines' note after a folded header."""
        line = self.document[row]
        left = self.gutter_width - int(self.scroll_offset.x)
        guide = Style(color=C.guide)
        glow_col = -1
        if self.effects.get("scope"):
            scope, headers = self._scope_info()
            if scope is not None and scope[0] < row <= scope[1]:
                glow_col = indent_of(self.document[scope[0]])
        if line.strip():
            cursor = self.cursor_location
            for col in range(0, indent_of(line), INDENT):
                if (row, col) != cursor:
                    style = Style(color=C.accent) if col == glow_col else guide
                    strip = _overlay(strip, left + col, "│", style)
        if row in self.folds:
            hidden = self.folds[row] - row
            note = f"⋯ {hidden} line{'s' if hidden != 1 else ''}"
            strip = _overlay(strip, left + len(line) + 2, note, Style(color=C.faint))
        return strip

    def _build_highlight_map(self) -> None:
        """Query tree-sitter only for the visible window plus one screen either side."""
        self._line_cache.clear()
        highlights = self._highlights
        highlights.clear()
        top = int(self.scroll_offset.y)
        if self.folds:
            info = self.wrapped_document._offset_to_line_info
            top = info[min(top, len(info) - 1)][0] if info else 0
        height = max(self.size.height, 40)
        lo, hi = max(0, top - height), top + 2 * height + sum(e - h for h, e in self.folds.items())
        for i, (row, start, end) in enumerate(self.matches):
            if lo <= row < hi:
                text = self.document[row]
                name = "pypraxis.match.current" if i == self.match_index else "pypraxis.match"
                b0, b1 = len(text[:start].encode()), len(text[:end].encode())
                highlights[row].append((b0, b1, name))
        if self.effects.get("rainbow"):
            if self._bracket_cache is None or self._bracket_cache[0] != self._edits:
                self._bracket_cache = (
                    self._edits,
                    bracket_depths(self.document.lines, self.document.line_count),
                )
            for row, found in self._bracket_cache[1].items():
                if lo <= row < hi:
                    text = self.document[row]
                    for col, depth in found:
                        if col >= len(text):
                            continue
                        b0 = len(text[:col].encode())
                        highlights[row].append(
                            (b0, b0 + len(text[col].encode()), f"pypraxis.bracket{depth % 3}")
                        )
        if not self._highlight_query:
            return
        captures = self.document.query_syntax_tree(self._highlight_query, (lo, 0), (hi, 0))
        for name, nodes in captures.items():
            for node in nodes:
                (sr, sc), (er, ec) = node.start_point, node.end_point
                if sr == er:
                    highlights[sr].append((sc, ec, name))
                else:
                    highlights[sr].append((sc, None, name))
                    for row in range(max(sr + 1, lo), min(er, hi)):
                        highlights[row].append((0, None, name))
                    highlights[er].append((0, ec, name))
        # find results paint over syntax colours
        for row in highlights:
            highlights[row].sort(key=lambda h: h[2].startswith("pypraxis."))

    def watch_scroll_y(self, old: float, new: float) -> None:
        super().watch_scroll_y(old, new)
        if int(old) != int(new):
            self._build_highlight_map()

    def enable_highlighting(self) -> None:
        if self.language == "python":
            return
        selection = self.selection
        scroll = self.scroll_offset
        folds = self.folds
        self.language = "python"  # rebuilds the document
        self._skipping = True
        self.selection = selection
        self._skipping = False
        if folds:
            self.folds = folds
            self._apply_folds()
        self.scroll_to(scroll.x, scroll.y, animate=False, immediate=True)

    def set_diagnostics(self, diags: list[Diagnostic]) -> None:
        self.diagnostics = {}
        for d in diags:
            self.diagnostics.setdefault(d.row, d)
        self._line_cache.clear()
        self.refresh()

    def set_trace_line(self, row: int | None) -> None:
        self.trace_line = row
        self._line_cache.clear()
        self.refresh()

    def set_error_line(self, row: int | None) -> None:
        self.error_line = row
        self._line_cache.clear()
        self.refresh()

    def set_matches(self, matches: list[tuple[int, int, int]], index: int = -1) -> None:
        self.matches = matches
        self.match_index = index
        self._build_highlight_map()
        self.refresh()

    # ── folding ──────────────────────────────────────────────────────────────

    def _set_document(self, text: str, language: str | None) -> None:
        self._edits += 1  # new text: bracket depths, block and map are recomputed
        super()._set_document(text, language)
        self.folds = {}
        self.matches = []
        self.wrapped_document = FoldedDocument(self.document, tab_width=self.indent_width)
        self.navigator = DocumentNavigator(self.wrapped_document)
        self._rewrap_and_refresh_virtual_size()

    def _apply_folds(self) -> None:
        hidden: set[int] = set()
        for header, end in self.folds.items():
            hidden.update(range(header + 1, end + 1))
        doc = self.wrapped_document
        if isinstance(doc, FoldedDocument):
            doc.hidden = hidden
        self._rewrap_and_refresh_virtual_size()
        self._build_highlight_map()
        self.scroll_cursor_visible()
        self.refresh()

    def _hidden(self, row: int) -> bool:
        doc = self.wrapped_document
        return isinstance(doc, FoldedDocument) and row in doc.hidden

    def action_toggle_fold(self, row: int | None = None) -> None:
        """Fold the block the cursor is in (or its header line); unfold if already folded."""
        row = self.cursor_location[0] if row is None else row
        if row in self.folds:
            del self.folds[row]
            self._apply_folds()
            return
        lines = self.document.lines
        for header in range(row, -1, -1):
            if header in self.folds:
                continue
            end = block_end(lines, header)
            if end is not None and end >= row:
                self.folds[header] = end
                if self.cursor_location[0] != header:
                    self._skipping = True
                    self.move_cursor((header, len(lines[header])))
                    self._skipping = False
                self._apply_folds()
                return
            if lines[header].strip() and indent_of(lines[header]) == 0 and header < row:
                break  # no block above at the top level
        self.app.notify("Nothing to fold here: put the cursor in an if, for, def, class …", timeout=2)

    def fold_all(self) -> None:
        lines = self.document.lines
        self.folds = {r: e for r in range(len(lines)) if (e := block_end(lines, r)) is not None}
        row = self.cursor_location[0]
        top = next((h for h, e in sorted(self.folds.items()) if h < row <= e), None)
        if top is not None:
            self._skipping = True
            self.move_cursor((top, len(lines[top])))
            self._skipping = False
        self._apply_folds()

    def unfold_all(self) -> None:
        if self.folds:
            self.folds = {}
            self._apply_folds()

    def _watch_selection(self, previous_selection: Selection, selection: Selection) -> None:
        if self.folds:
            # Textual caches drawn lines by screen row and assumes screen row == file line.
            # Below a fold they differ, so a moved cursor would never be redrawn.
            self._line_cache.clear()
        if self.folds and not self._skipping:
            row = selection.end[0]
            opened = [h for h, e in self.folds.items() if h < row <= e]
            if opened:
                for header in opened:
                    del self.folds[header]
                self._apply_folds()  # a jump into a folded block opens it
        super()._watch_selection(previous_selection, selection)

    def _gutter_click(self, event: events.MouseEvent) -> bool:
        """A press on the ▾ / ▸ column folds or unfolds; on a ● dot it shows the problem."""
        if event.x != 0 or not self.show_line_numbers or event.button != 1:
            return False
        row = self.wrapped_document.offset_to_location((0, event.y + int(self.scroll_offset.y)))[0]
        if row in self.diagnostics and row not in self.folds:
            self.post_message(self.MarkerClicked(row))
        elif row in self.folds or block_end(self.document.lines, row) is not None:
            self.action_toggle_fold(row)
        else:
            return False
        return True

    # ── room below the last line ─────────────────────────────────────────────

    def _refresh_size(self) -> None:
        # Scroll past the end, so there is always empty space below the code to click into.
        width, _ = self.document.get_size(self.indent_width)
        room = max(0, self.scrollable_content_region.height - 3)
        self.virtual_size = Size(width + self.gutter_width + 1, self.wrapped_document.height + room)
        self._refresh_scrollbars()

    def on_resize(self) -> None:
        self._refresh_size()

    def add_lines(self, count: int) -> None:
        """Append empty lines so that rows below the code exist (one undo step)."""
        if count <= 0 or self.read_only:
            return
        end = self.document.end
        self._skipping = True
        try:
            self.replace("\n" * count, end, end, maintain_selection_offset=True)
        finally:
            self._skipping = False

    def ensure_line(self, row: int) -> None:
        """Make sure 0-based `row` exists."""
        self.add_lines(row - self.document.line_count + 1)

    async def _on_mouse_down(self, event: events.MouseDown) -> None:
        if self._gutter_click(event):
            # don't start a mouse selection: it grabs the mouse and hides the cursor,
            # and after the lines shift the terminal could leave it stuck that way
            event.stop()
            self.focus()
            self._end_mouse_selection()
            self._restart_blink()
            return
        if self._map_click(event):
            event.stop()
            event.prevent_default()
            self.focus()
            return
        # a click in the empty space under the code creates the lines down to that row
        offset = event.y + int(self.scroll_offset.y)
        below = offset - self.wrapped_document.height
        if below >= 0 and event.x >= self.gutter_width and event.button == 1:
            self.add_lines(below + 1)
        await super()._on_mouse_down(event)

    def _skip_hidden(self, direction: int, select: bool) -> None:
        row, col = self.cursor_location
        guard = 0
        while self._hidden(row) and guard < 1000:
            guard += 1
            header = max(h for h, e in self.folds.items() if h < row <= e)
            end = self.folds[header]
            target = header if direction < 0 else end + 1
            if target >= self.document.line_count:
                target = header
                direction = -1
            row = target
        if row != self.cursor_location[0]:
            self.move_cursor((row, min(col, len(self.document[row]))), select=select)

    def action_cursor_up(self, select: bool = False) -> None:
        self._skipping = True
        try:
            super().action_cursor_up(select)
            self._skip_hidden(-1, select)
        finally:
            self._skipping = False

    def action_cursor_down(self, select: bool = False) -> None:
        self._skipping = True
        try:
            super().action_cursor_down(select)
            self._skip_hidden(1, select)
        finally:
            self._skipping = False

    def action_select_all(self) -> None:
        self._skipping = True
        try:
            self.select_all()
        finally:
            self._skipping = False

    def edit(self, edit):
        # count the change before TextArea rebuilds the highlights, or the bracket
        # cache would still describe the old text
        self._edits += 1
        result = super().edit(edit)
        if self.folds:
            top, bottom = edit.top[0], edit.bottom[0]
            delta = result.end_location[0] - bottom
            lines = self.document.lines
            kept: dict[int, int] = {}
            for header, end in self.folds.items():
                if end < top:
                    kept[header] = end
                    continue
                if header > bottom:
                    header += delta
                elif not (header == top == bottom and delta == 0):
                    continue  # the edit touched the folded block: open it
                new_end = block_end(lines, header)
                if new_end is not None:
                    kept[header] = new_end
            if kept != self.folds:
                self.folds = kept
                self._apply_folds()
        return result

    def _undo_batch(self, edits) -> None:
        self._edits += 1
        super()._undo_batch(edits)

    def _redo_batch(self, edits) -> None:
        self._edits += 1
        super()._redo_batch(edits)

    def undo(self) -> None:
        super().undo()
        self.unfold_all()

    def redo(self) -> None:
        super().redo()
        self.unfold_all()

    # ── moving lines ─────────────────────────────────────────────────────────

    def action_move_lines(self, direction: int) -> None:
        if self.read_only:
            return
        rows = self._selected_rows()
        lines = self.document.lines
        if (direction < 0 and rows.start == 0) or (direction > 0 and rows.stop >= len(lines)):
            return
        if direction < 0:
            span = range(rows.start - 1, rows.stop)
            block = lines[span.start : span.stop]
            new = block[1:] + block[:1]
        else:
            span = range(rows.start, rows.stop + 1)
            block = lines[span.start : span.stop]
            new = block[-1:] + block[:-1]
        (r1, c1), (r2, c2) = self.selection
        last = span.stop - 1
        self._replace_via_keyboard("\n".join(new), (span.start, 0), (last, len(lines[last])))
        self.selection = Selection((r1 + direction, c1), (r2 + direction, c2))

    # ── snippets ─────────────────────────────────────────────────────────────

    def _expand_snippet(self) -> bool:
        if not self.selection.is_empty:
            return False
        row, col = self.cursor_location
        line = self.document[row]
        word = line[:col].strip()
        if line[col:].strip() or word not in learn.SNIPPETS:
            return False
        start = col - len(word)
        text, stops = learn.expand(learn.SNIPPETS[word][1], " " * indent_of(line))
        self._replace_via_keyboard(text, (row, start), (row, col))
        self._stops = [(row + offset, stop) for offset, stop in stops]
        self._stop_anchor = (row, start)
        self._next_stop()
        return True

    def _next_stop(self) -> bool:
        cursor_row, cursor_col = self.cursor_location
        while self._stops:
            row, stop = self._stops.pop(0)
            if row >= self.document.line_count:
                break
            line = self.document[row]
            if self._stop_anchor is not None:
                frm = self._stop_anchor[1] if self._stop_anchor[0] == row else 0
                self._stop_anchor = None
            else:
                frm = cursor_col if cursor_row == row else 0
            at = line.find(stop, frm)
            if at >= 0:
                self.selection = Selection((row, at), (row, at + len(stop)))
                return True
        self._stops = []
        return False

    # ── helpers ──────────────────────────────────────────────────────────────

    def current_word(self) -> tuple[str, tuple[int, int]]:
        row, col = self.cursor_location
        before = self.document[row][:col]
        m = WORD_RE.search(before)
        word = m.group(0) if m else ""
        return word, (row, col - len(word))

    def _in_string_or_comment(self) -> bool:
        row, col = self.cursor_location
        line = self.document[row][:col]
        quote = None
        for ch in line:
            if quote:
                if ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
            elif ch == "#":
                return True
        return quote is not None

    # ── keys ─────────────────────────────────────────────────────────────────

    async def _on_key(self, event: events.Key) -> None:
        key = event.key
        if self._selecting:  # a mouse press whose release never arrived: typing wins
            self._end_mouse_selection()
        if self.popup_open and key in ("up", "down", "tab", "enter", "escape", "pageup", "pagedown"):
            event.stop()
            event.prevent_default()
            self.post_message(self.PopupKey(key))
            return
        if key == "tab" and not self.read_only:
            if not self.selection.is_empty:
                event.stop()
                event.prevent_default()
                self._shift_rows(INDENT)
                return
            if self._stops and self._next_stop():
                event.stop()
                event.prevent_default()
                return
            if self._expand_snippet():
                event.stop()
                event.prevent_default()
                return
        if key == "escape":
            self._stops = []
            event.stop()
            event.prevent_default()
            self.post_message(self.PopupKey("escape"))
            return
        if self.read_only:
            return
        if key == "enter":
            event.stop()
            event.prevent_default()
            self._newline()
            return
        char = event.character
        if event.is_printable and char:
            if self._handle_pair(char):
                event.stop()
                event.prevent_default()
                self.post_message(self.Typed(self, char))
                return
            await super()._on_key(event)
            self.post_message(self.Typed(self, char))
            return
        await super()._on_key(event)

    def _newline(self) -> None:
        row, col = self.cursor_location
        line = self.document[row]
        before, after = line[:col], line[col:]
        indent = len(before) - len(before.lstrip(" "))
        indent = min(indent, len(before))
        stripped = before.rstrip()
        if stripped.endswith(":") and not self._in_string_or_comment():
            indent += INDENT
        elif stripped.endswith(("(", "[", "{")):
            indent += INDENT
        elif DEDENT_RE.match(before) and not after.strip():
            indent = max(0, indent - INDENT)
        text = "\n" + " " * indent
        start, end = self.selection
        # Between a bracket pair: put the closer on its own line.
        if stripped.endswith(("(", "[", "{")) and after[:1] in CLOSERS and self.selection.is_empty:
            closer_indent = " " * max(0, indent - INDENT)
            self._replace_via_keyboard(text + "\n" + closer_indent, start, end)
            self.move_cursor((row + 1, indent))
            return
        self._replace_via_keyboard(text, start, end)

    def _handle_pair(self, char: str) -> bool:
        """Auto-close brackets and quotes, and type over closers. True if handled."""
        if not self.selection.is_empty:
            if char in PAIRS:
                start, end = sorted(self.selection)
                selected = self.selected_text
                self._replace_via_keyboard(char + selected + PAIRS[char], start, end)
                return True
            return False
        row, col = self.cursor_location
        line = self.document[row]
        nxt = line[col : col + 1]
        prev = line[col - 1 : col] if col else ""
        if char == "{" and self._brace_in_string(row, col):
            return True
        if char in CLOSERS or char in "\"'":
            if nxt == char and (char in CLOSERS or self._in_string_or_comment()):
                self.move_cursor((row, col + 1))
                return True
        if char in PAIRS and not self._in_string_or_comment():
            if char in "\"'":
                # don't pair after a letter (prefixes like f" are fine) or inside words
                if prev.isalnum() and prev not in ("f", "r", "b", "u", "F", "R", "B", "U"):
                    return False
                if nxt and (nxt.isalnum() or nxt == "_"):
                    return False
            elif char == "(" and self._wrap_call(row, col):
                return True
            elif nxt and (nxt.isalnum() or nxt == "_"):
                return False
            self._replace_via_keyboard(char + PAIRS[char], (row, col), (row, col))
            self.move_cursor((row, col + 1))
            return True
        return False

    def _wrap_call(self, row: int, col: int) -> bool:
        """``print|"hello"`` + ( gives ``print("hello")``: the call takes what follows it."""
        line = self.document[row]
        word = re.search(r"[A-Za-z_][A-Za-z0-9_]*$", line[:col])
        if not word or keyword.iskeyword(word.group(0)):  # if(x): is not a call
            return False
        end = expression_end(line, col)
        if end is None:
            return False
        self._replace_via_keyboard("(" + line[col:end] + ")", (row, col), (row, end))
        self.move_cursor((row, col + 1))
        return True

    def _brace_in_string(self, row: int, col: int) -> bool:
        """``{`` inside a plain string: make it an f-string and close the brace. True if handled."""
        line = self.document[row]
        quote_at = string_start(line, col)
        if quote_at is None:
            return False
        nxt = line[col : col + 1]
        if nxt and (nxt.isalnum() or nxt == "_" or nxt == "{"):
            return False
        prefix = line[max(0, quote_at - 2) : quote_at].lower()
        if "b" in prefix:
            return False
        if "f" not in prefix:
            if not needs_f_prefix(line, quote_at):
                return False
            self._replace_via_keyboard("f", (row, quote_at), (row, quote_at))
            col += 1
        self._replace_via_keyboard("{}", (row, col), (row, col))
        self.move_cursor((row, col + 1))
        return True

    async def _on_paste(self, event: events.Paste) -> None:
        """Pasted lines take the indent of the place they land, not the one they were copied from."""
        if self.read_only:
            return
        event.stop()
        event.prevent_default()
        start, end = sorted(self.selection)
        text = event.text
        before = self.document[start[0]][: start[1]]
        if "\n" in text.strip("\r\n") and not before.strip():
            text = reindent_paste(text, len(before))
        if result := self._replace_via_keyboard(text, start, end):
            self.move_cursor(result.end_location)
        self.focus()

    def action_delete_left(self) -> None:
        if self.read_only:
            return
        if self.selection.is_empty:
            row, col = self.cursor_location
            line = self.document[row]
            before = line[:col]
            # delete an empty pair in one go: (|)
            if col and line[col - 1 : col] in PAIRS and line[col : col + 1] == PAIRS[line[col - 1]]:
                self._delete_via_keyboard((row, col - 1), (row, col + 1))
                return
            # in leading whitespace, go back to the previous indent stop
            if before and not before.strip():
                stop = ((col - 1) // INDENT) * INDENT
                self._delete_via_keyboard((row, stop), (row, col))
                return
        super().action_delete_left()

    def _selected_rows(self) -> range:
        (r1, _), (r2, c2) = sorted(self.selection)
        if r2 > r1 and c2 == 0:
            r2 -= 1
        return range(r1, r2 + 1)

    def action_toggle_comment(self) -> None:
        rows = self._selected_rows()
        lines = [self.document[r] for r in rows]
        code = [line for line in lines if line.strip()]
        if not code:
            return
        indent = min(len(line) - len(line.lstrip()) for line in code)
        uncomment = all(line.lstrip().startswith("#") for line in code)
        new = []
        for line in lines:
            if not line.strip():
                new.append(line)
            elif uncomment:
                i = line.index("#")
                rest = line[i + 1 :]
                new.append(line[:i] + (rest[1:] if rest.startswith(" ") else rest))
            else:
                new.append(line[:indent] + "# " + line[indent:])
        self._replace_rows(rows, new)

    def action_dedent(self) -> None:
        self._shift_rows(-INDENT)

    def _shift_rows(self, by: int) -> None:
        """Indent (or dedent) every selected line; the lines stay selected so Tab can repeat."""
        if self.read_only:
            return
        had_selection = not self.selection.is_empty
        rows = self._selected_rows()
        self._replace_rows(rows, indent_rows([self.document[r] for r in rows], by))
        if had_selection:
            last = rows.stop - 1
            self.selection = Selection((rows.start, 0), (last, len(self.document[last])))

    def surround_with(self, index: int) -> None:
        """Put the selected lines (or the cursor's line) inside an if/for/try/... block."""
        if self.read_only:
            return
        _label, header, placeholder, after = BLOCKS[index]
        rows = self._selected_rows()
        new, at = surround([self.document[r] for r in rows], header, after)
        start = (rows.start, 0)
        end = (rows.stop - 1, len(self.document[rows.stop - 1]))
        self._replace_via_keyboard("\n".join(new), start, end)
        if placeholder:
            col = at + header.index(placeholder)
            self.selection = Selection((rows.start, col), (rows.start, col + len(placeholder)))
        else:
            self.move_cursor((rows.start, len(new[0])))

    def action_duplicate_line(self) -> None:
        row, col = self.cursor_location
        line = self.document[row]
        self._replace_via_keyboard(line + "\n", (row, 0), (row, 0))
        self.move_cursor((row + 1, col))

    def _replace_rows(self, rows: range, new: list[str]) -> None:
        start = (rows.start, 0)
        end = (rows.stop - 1, len(self.document[rows.stop - 1]))
        row, col = self.cursor_location
        old_len = len(self.document[row]) if row in rows else 0
        self._replace_via_keyboard("\n".join(new), start, end)
        if row in rows:
            delta = len(new[row - rows.start]) - old_len
            self.move_cursor((row, max(0, col + delta)))
