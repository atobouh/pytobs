"""Small dialogs and panels: name prompts, the outline, help cards, find bar, file sidebar."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import DirectoryTree, Input, OptionList, Static
from textual.widgets.option_list import Option

from .theme import C

SKIP_NAMES = {"__pycache__", "node_modules", "venv", "env", "site-packages", "dist", "build"}

_CARD = f"""
    background: {C.base} 55%; align-horizontal: center;
"""
_PANEL = f"""
    width: 64; max-width: 92%; height: auto; margin-top: 3; background: {C.surface}; padding: 1 2;
"""


class TextPrompt(ModalScreen[str | None]):
    """Ask for one line of text: a file name, a new variable name."""

    DEFAULT_CSS = f"""
    TextPrompt {{ {_CARD} }}
    TextPrompt > Vertical {{ {_PANEL} }}
    TextPrompt #title {{ color: $c-text; height: 1; }}
    TextPrompt #hint {{ color: $c-muted; height: auto; margin-bottom: 1; }}
    TextPrompt Input, TextPrompt Input:focus {{
        border: none; background: $c-overlay; color: $c-text; padding: 0 1; height: 1;
    }}
    TextPrompt #keys {{ color: $c-faint; height: 1; margin-top: 1; }}
    """
    BINDINGS = [Binding("escape", "cancel", "Cancel", show=False)]

    def __init__(self, title: str, hint: str, value: str = "", placeholder: str = "", ok: str = "OK") -> None:
        super().__init__()
        self._title, self._hint, self._value, self._placeholder, self._ok = (
            title,
            hint,
            value,
            placeholder,
            ok,
        )

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self._title, id="title")
            yield Static(self._hint, id="hint")
            yield Input(value=self._value, placeholder=self._placeholder, id="answer")
            yield Static(f"Enter {self._ok}   Esc cancel", id="keys")

    def on_mount(self) -> None:
        field = self.query_one(Input)
        stem = Path(self._value).stem if "." in self._value else self._value
        field.selection = (0, len(stem)) if stem else field.selection  # type over the name, keep .py

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmPrompt(ModalScreen[bool]):
    DEFAULT_CSS = f"""
    ConfirmPrompt {{ {_CARD} }}
    ConfirmPrompt > Vertical {{ {_PANEL} }}
    ConfirmPrompt #title {{ color: $c-text; height: auto; }}
    ConfirmPrompt #keys {{ color: $c-faint; height: 1; margin-top: 1; }}
    """
    BINDINGS = [
        Binding("enter,y", "answer(True)", show=False),
        Binding("escape,n", "answer(False)", show=False),
    ]

    def __init__(self, question: str, ok: str) -> None:
        super().__init__()
        self._question, self._ok = question, ok

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self._question, id="title")
            yield Static(f"Enter {self._ok}   Esc keep it", id="keys")

    def action_answer(self, yes: bool) -> None:
        self.dismiss(yes)


class OutlineScreen(ModalScreen[int | None]):
    """Functions and classes in this file. Type to filter, :42 to go to line 42."""

    DEFAULT_CSS = f"""
    OutlineScreen {{ {_CARD} }}
    OutlineScreen > Vertical {{ width: 72; max-width: 92%; height: auto; margin-top: 3; background: $c-surface; padding: 1 2; }}
    OutlineScreen Input, OutlineScreen Input:focus {{
        border: none; background: $c-overlay; color: $c-text; padding: 0 1; height: 1; margin-bottom: 1;
    }}
    OutlineScreen OptionList, OutlineScreen OptionList:focus {{
        border: none; background: $c-surface; max-height: 18; padding: 0;
    }}
    OutlineScreen OptionList > .option-list--option-highlighted {{ background: $c-overlay; }}
    OutlineScreen #keys {{ color: $c-faint; height: 1; margin-top: 1; }}
    """
    BINDINGS = [Binding("escape", "cancel", show=False)]

    def __init__(self, items: list[tuple[int, int, str, str]], current_row: int, line_count: int) -> None:
        super().__init__()
        self.items = items
        self.current_row = current_row
        self.line_count = line_count
        self._rows: list[int] = []

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Input(placeholder="filter functions and classes   ·   :42 goes to line 42")
            yield OptionList()
            yield Static("↑↓ choose   Enter jump   Esc close", id="keys")

    def on_mount(self) -> None:
        self._fill("")
        here = [i for i, row in enumerate(self._rows) if row <= self.current_row]
        if here:
            self.query_one(OptionList).highlighted = here[-1]

    def _fill(self, query: str) -> None:
        options = self.query_one(OptionList)
        options.clear_options()
        self._rows = []
        q = query.strip().lower()
        if q.startswith(":"):
            digits = q[1:].strip()
            if digits.isdigit():
                line = max(1, min(int(digits), 100_000))
                label = Text.assemble(("Go to line ", C.muted), (str(line), C.text))
                if line > self.line_count:
                    label.append(f"   adds {line - self.line_count} empty lines", style=C.faint)
                options.add_option(Option(label))
                self._rows.append(line - 1)
                options.highlighted = 0
            return
        for row, depth, kind, label in self.items:
            if q and q not in label.lower():
                continue
            t = Text("  " * depth)
            t.append("ƒ " if kind == "def" else "c ", style=C.accent if kind == "def" else C.keyword)
            t.append(label, style=C.text)
            t.append(f"   {row + 1}", style=C.faint)
            options.add_option(Option(t))
            self._rows.append(row)
        if not self._rows:
            hint = "No functions or classes yet." if not q else "Nothing matches."
            options.add_option(Option(Text(hint, style=C.muted), disabled=True))
        else:
            options.highlighted = 0

    def on_input_changed(self, event: Input.Changed) -> None:
        self._fill(event.value)

    def on_key(self, event: events.Key) -> None:
        options = self.query_one(OptionList)
        if event.key in ("up", "down", "pageup", "pagedown"):
            event.stop()
            {
                "up": options.action_cursor_up,
                "down": options.action_cursor_down,
                "pageup": options.action_page_up,
                "pagedown": options.action_page_down,
            }[event.key]()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        index = self.query_one(OptionList).highlighted
        self.dismiss(self._rows[index] if index is not None and index < len(self._rows) else None)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_index < len(self._rows):
            self.dismiss(self._rows[event.option_index])

    def action_cancel(self) -> None:
        self.dismiss(None)


class HelpCard(ModalScreen[None]):
    """Plain-English help for the word under the cursor (F1)."""

    DEFAULT_CSS = f"""
    HelpCard {{ {_CARD} }}
    HelpCard > Vertical {{ width: 76; max-width: 92%; height: auto; max-height: 80%; margin-top: 3;
        background: $c-surface; padding: 1 2; overflow-y: auto; }}
    """

    def __init__(self, body) -> None:
        super().__init__()
        self.body = body  # a Text, or any Rich renderable

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.body)

    def on_key(self, event: events.Key) -> None:
        event.stop()
        panel = self.query_one(Vertical)
        scroll = {
            "up": lambda: panel.scroll_relative(y=-1, animate=False),
            "down": lambda: panel.scroll_relative(y=1, animate=False),
            "pageup": lambda: panel.scroll_page_up(animate=False),
            "pagedown": lambda: panel.scroll_page_down(animate=False),
            "home": lambda: panel.scroll_home(animate=False),
            "end": lambda: panel.scroll_end(animate=False),
        }.get(event.key)
        if scroll:
            scroll()  # long explanations scroll; any other key closes
        else:
            self.dismiss(None)

    def on_click(self) -> None:
        self.dismiss(None)


class FindBar(Horizontal):
    """Find and replace, under the editor."""

    DEFAULT_CSS = """
    FindBar { height: 1; display: none; background: $c-surface; margin-top: 1; }
    FindBar.show { display: block; }
    FindBar Input, FindBar Input:focus {
        border: none; height: 1; padding: 0 1; background: $c-overlay; color: $c-text; width: 1fr;
    }
    FindBar .label { width: auto; color: $c-muted; padding: 0 1; }
    FindBar #findinfo { width: auto; min-width: 12; color: $c-muted; padding: 0 1; }
    """

    def compose(self) -> ComposeResult:
        yield Static("find", classes="label")
        yield Input(placeholder="text", id="find")
        yield Static("replace", classes="label")
        yield Input(placeholder="with", id="replace")
        yield Static("", id="findinfo")


class FileTree(DirectoryTree):
    """The files sidebar (Alt+E)."""

    ICON_NODE = "▸ "
    ICON_NODE_EXPANDED = "▾ "
    ICON_FILE = "  "

    DEFAULT_CSS = """
    FileTree { width: 30; background: $c-mantle; color: $c-text; padding: 1 1; scrollbar-size-vertical: 1; }
    FileTree:focus .tree--cursor { background: $c-overlay; }
    FileTree .tree--cursor { background: $c-surface; }
    FileTree .directory-tree--folder { color: $c-accent; text-style: none; }
    FileTree .directory-tree--extension { color: $c-muted; text-style: none; }
    FileTree .directory-tree--hidden { color: $c-faint; }
    """
    BINDINGS = [
        Binding("n", "act('new')", "New file", show=False),
        Binding("f", "act('folder')", "New folder", show=False),
        Binding("r,f2", "act('rename')", "Rename", show=False),
        Binding("delete", "act('delete')", "Delete", show=False),
    ]

    class Act(Message):
        def __init__(self, what: str, path: Path) -> None:
            super().__init__()
            self.what = what
            self.path = path

    def filter_paths(self, paths: Iterable[Path]) -> Iterable[Path]:
        return [
            p
            for p in paths
            if not p.name.startswith(".")
            and p.name not in SKIP_NAMES
            and not p.name.endswith(".pypraxis-tmp")
        ]

    def selected_path(self) -> Path:
        node = self.cursor_node
        if node is None or node.data is None:
            return Path(self.path)
        return Path(node.data.path)

    def action_act(self, what: str) -> None:
        self.post_message(self.Act(what, self.selected_path()))


class GitScreen(ModalScreen["Path | None"]):
    """Start a repository, commit everything, push and pull. Dismisses with a file to open, if any."""

    DEFAULT_CSS = f"""
    GitScreen {{ {_CARD} }}
    GitScreen > Vertical {{ width: 84; max-width: 94%; height: auto; max-height: 90%; margin-top: 2;
        background: $c-surface; padding: 1 2; }}
    GitScreen #head {{ height: auto; }}
    GitScreen #files {{ height: auto; max-height: 14; margin: 1 0; overflow-y: auto; }}
    GitScreen Input, GitScreen Input:focus {{
        border: none; background: $c-overlay; color: $c-text; padding: 0 1; height: 1;
    }}
    GitScreen #keys {{ color: $c-faint; height: auto; margin-top: 1; }}
    GitScreen #log {{ color: $c-muted; height: auto; max-height: 8; margin-top: 1; overflow-y: auto; }}
    """
    BINDINGS = [
        Binding("escape", "close", show=False),
        Binding("enter", "init", show=False),
        Binding("alt+p", "push", show=False),
        Binding("alt+l", "pull", show=False),
        Binding("alt+r", "remote", show=False),
        Binding("alt+i", "ignore", show=False),
        Binding("alt+h", "history", show=False),
    ]

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = folder
        self.st = None
        self.busy = False

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text("Git", style=C.text), id="head")
            yield Static(id="files")
            yield Input(placeholder="what did you change?  Enter commits everything", id="message")
            yield Static(id="keys")
            yield Static(id="log")

    def on_mount(self) -> None:
        self.query_one(Input).display = False
        self.refresh_status()

    # ── drawing ──────────────────────────────────────────────────────────────

    def refresh_status(self) -> None:
        self.run_worker(self._load(), exclusive=True, group="git")

    async def _load(self) -> None:
        from . import git

        if not git.git_bin():
            self.st = None
            self._draw_missing()
            return
        self.st = await git.status(self.folder)
        self._draw()

    def _draw_missing(self) -> None:
        head = Text()
        head.append("Git", style=Style(color=C.text, bold=True))
        head.append("\n\nGit isn't installed on this computer. In PowerShell:\n\n", style=C.muted)
        head.append("  winget install Git.Git\n\n", style=C.callable)
        head.append("then close and reopen pypraxis.", style=C.muted)
        self.query_one("#head", Static).update(head)
        self.query_one("#keys", Static).update(Text("Esc close", style=C.faint))

    def _draw(self) -> None:
        st = self.st
        head = Text()
        head.append("Git", style=Style(color=C.text, bold=True))
        files = Text()
        field = self.query_one(Input)
        if st is None or st.root is None:
            head.append(f"\n\n{short(self.folder)} is not a Git repository yet.", style=C.muted)
            self.query_one("#files", Static).update(Text(""))
            keys = Text()
            keys.append("Enter", style=C.text)
            keys.append(
                "  start one here: git init, plus a .gitignore that keeps .venv, caches and .env out",
                style=C.muted,
            )
            keys.append("\nEsc", style=C.text)
            keys.append("    close", style=C.muted)
            self.query_one("#head", Static).update(head)
            self.query_one("#keys", Static).update(keys)
            field.display = False
            self.set_focus(None)
            return
        head.append(f"   {st.branch or 'main'}", style=C.accent)
        n = len(st.changes)
        head.append(f"  {G_SEP}  {n} change{'s' if n != 1 else ''}", style=C.muted if n else C.faint)
        if st.ahead:
            head.append(f"  ↑{st.ahead} to push", style=C.warn)
        if st.behind:
            head.append(f"  ↓{st.behind} to pull", style=C.warn)
        head.append("\n")
        head.append(short(st.root), style=C.faint)
        if st.remote:
            head.append("  →  " + st.remote.removesuffix(".git").replace("https://", ""), style=C.faint)
        else:
            head.append("  →  not on GitHub yet (Alt+R adds the link)", style=C.faint)
        colors = {"M": C.warn, "A": C.ok, "D": C.error, "R": C.accent, "?": C.ok, "U": C.error}
        for code, path in st.changes[:200]:
            mark = code.strip()[:1] or "M"
            label = {
                "?": "new",
                "M": "changed",
                "A": "added",
                "D": "deleted",
                "R": "renamed",
                "U": "conflict",
            }.get(mark, code)
            files.append(f"  {label:<9}", style=colors.get(mark, C.muted))
            files.append(path + "\n", style=C.text)
        if not st.changes:
            files.append(
                "  Nothing to commit: everything is saved in Git." if st.commits else "  No files yet.",
                style=C.faint,
            )
        self.query_one("#head", Static).update(head)
        self.query_one("#files", Static).update(files)
        keys = Text()
        for key, label in (
            ("Enter", "commit all"),
            ("Alt+P", "push"),
            ("Alt+L", "pull"),
            ("Alt+R", "GitHub link"),
            ("Alt+I", ".gitignore"),
            ("Esc", "close"),
        ):
            keys.append(key, style=C.text)
            keys.append(f" {label}    ", style=C.muted)
        self.query_one("#keys", Static).update(keys)
        field.display = True
        field.focus()

    def show_log(self, text: str, ok: bool = True) -> None:
        lines = text.strip().splitlines()[-12:]
        self.query_one("#log", Static).update(Text("\n".join(lines), style=C.muted if ok else C.error))

    # ── actions ──────────────────────────────────────────────────────────────

    def _act(self, job) -> None:
        if self.busy:
            return
        self.busy = True
        self.show_log("working…")

        async def wrapped() -> None:
            try:
                await job()
            finally:
                self.busy = False
                await self._load()

        self.run_worker(wrapped(), group="git-act")

    def action_close(self) -> None:
        self.dismiss(None)

    def action_init(self) -> None:
        if self.st is not None and self.st.root is None:
            from . import git

            async def job() -> None:
                res = await git.init(self.folder)
                self.show_log(res.out or "Started a repository.", res.ok)

            self._act(job)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        message = event.value.strip()
        st = self.st
        if st is not None and st.root is None:
            self.action_init()
            return
        if not st or not st.root:
            return
        if not st.changes:
            self.show_log("Nothing to commit.")
            return
        if not message:
            self.show_log("Write a short message first: what did you change?", ok=False)
            return
        self._commit(message)

    def _commit(self, message: str) -> None:
        from . import git

        root = self.st.root

        async def job() -> None:
            res = await git.commit_all(root, message)
            if git.needs_identity(res):
                self.show_log("Git needs your name and email once (they go into every commit).", ok=False)
                self.app.call_later(self._ask_identity, message)
                return
            if res.ok:
                self.query_one(Input).value = ""
            self.show_log(res.out, res.ok)

        self._act(job)

    def _ask_identity(self, message: str) -> None:
        def got_name(name: str | None) -> None:
            if name:
                self.app.push_screen(
                    TextPrompt(
                        "Your email", "The one on your GitHub account, so commits link to you.", ok="save"
                    ),
                    lambda email: got_email(name, email),
                )

        def got_email(name: str, email: str | None) -> None:
            if not email:
                return
            from . import git

            async def job() -> None:
                res = await git.set_identity(self.st.root, name, email)
                self.show_log(res.out or "Saved. Committing…", res.ok)
                if res.ok:
                    res = await git.commit_all(self.st.root, message)
                    if res.ok:
                        self.query_one(Input).value = ""
                    self.show_log(res.out, res.ok)

            self._act(job)

        self.app.push_screen(
            TextPrompt("Your name", "Shown on your commits, e.g. Ada Lovelace.", ok="next"), got_name
        )

    def action_push(self) -> None:
        st = self.st
        if not st or not st.root:
            return
        if not st.remote:
            self.action_remote()
            return
        from . import git

        async def job() -> None:
            self.show_log("pushing… (the first time, a GitHub sign-in window may open)")
            res = await git.push(st.root, st)
            self.show_log(res.out or "Pushed.", res.ok)

        self._act(job)

    def action_pull(self) -> None:
        st = self.st
        if not st or not st.root or not st.remote:
            return
        from . import git

        async def job() -> None:
            res = await git.pull(st.root)
            self.show_log(res.out, res.ok)

        self._act(job)

    def action_remote(self) -> None:
        st = self.st
        if not st or not st.root:
            return

        def got(url: str | None) -> None:
            url = github_url(url or "")
            if not url:
                return
            from . import git

            async def job() -> None:
                res = await git.set_remote(st.root, url, bool(st.remote))
                self.show_log(res.out or f"Linked to {url}. Alt+P pushes.", res.ok)

            self._act(job)

        self.app.push_screen(
            TextPrompt(
                "GitHub repository",
                "Create an empty repository on github.com first, then paste its address\n"
                "(https://github.com/you/project, or just you/project).",
                value=st.remote,
                ok="link",
            ),
            got,
        )

    def action_history(self) -> None:
        self.dismiss("history")  # the app opens the history of the file in focus

    def action_ignore(self) -> None:
        if self.st and self.st.root:
            ignore = self.st.root / ".gitignore"
            if not ignore.exists():
                from . import git

                ignore.write_text(git.GITIGNORE, encoding="utf-8")
            self.dismiss(ignore)


G_SEP = "·"


def short(path: Path) -> str:
    try:
        return "~/" + path.resolve().relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        return str(path)


def github_url(text: str) -> str:
    """Accept https://github.com/you/repo, github.com/you/repo, you/repo or a git@ address."""
    text = text.strip().removesuffix("/")
    if not text:
        return ""
    if text.startswith(("https://", "http://", "git@", "ssh://")):
        return text if text.startswith(("git@", "ssh://")) or text.endswith(".git") else text + ".git"
    if text.startswith("github.com/"):
        return "https://" + text + ".git"
    if text.count("/") == 1 and " " not in text:
        return f"https://github.com/{text}.git"
    return text


class HistoryScreen(ModalScreen[int | None]):
    """Earlier committed versions of one file. Enter brings the chosen one back into the editor."""

    DEFAULT_CSS = f"""
    HistoryScreen {{ {_CARD} }}
    HistoryScreen > Vertical {{ width: 84; max-width: 94%; height: auto; margin-top: 3; background: $c-surface; padding: 1 2; }}
    HistoryScreen #title {{ height: auto; margin-bottom: 1; }}
    HistoryScreen OptionList, HistoryScreen OptionList:focus {{
        border: none; background: $c-surface; max-height: 18; padding: 0;
    }}
    HistoryScreen OptionList > .option-list--option-highlighted {{ background: $c-overlay; }}
    HistoryScreen #keys {{ color: $c-faint; height: auto; margin-top: 1; }}
    """
    BINDINGS = [Binding("escape", "cancel", show=False)]

    def __init__(self, name: str, versions: list) -> None:
        super().__init__()
        self.file_name = name
        self.versions = versions

    def compose(self) -> ComposeResult:
        title = Text()
        title.append("History of ", style=C.muted)
        title.append(self.file_name, style=Style(color=C.text, bold=True))
        options = []
        for v in self.versions:
            t = Text()
            t.append(f"{v.sha}  ", style=C.faint)
            t.append(f"{v.when:<16}", style=C.accent)
            t.append(v.message, style=C.text)
            options.append(Option(t))
        with Vertical():
            yield Static(title, id="title")
            yield OptionList(*options)
            yield Static(
                "Enter bring this version back into the editor (Ctrl+Z undoes)   Esc close", id="keys"
            )

    def on_mount(self) -> None:
        self.query_one(OptionList).highlighted = 0
        self.query_one(OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option_index)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ThemeScreen(ModalScreen[str | None]):
    """Pick a colour theme. The app recolours as you move through the list."""

    DEFAULT_CSS = """
    ThemeScreen { background: transparent; align: right top; }
    ThemeScreen > Vertical { width: 64; margin-right: 2; max-width: 92%; height: auto; margin-top: 3; background: $c-surface; padding: 1 2; }
    ThemeScreen OptionList, ThemeScreen OptionList:focus { border: none; background: $c-surface; padding: 0; height: auto; }
    ThemeScreen OptionList > .option-list--option-highlighted { background: $c-overlay; }
    ThemeScreen #keys { color: $c-faint; height: 1; margin-top: 1; }
    """
    BINDINGS = [Binding("escape", "cancel", show=False)]

    def __init__(self, names: list[str], current: str, preview) -> None:
        super().__init__()
        self.names = names
        self.current = current
        self.preview = preview

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(Text("Theme", style=Style(color=C.text, bold=True)), id="title")
            yield OptionList(*[Option(self._label(n)) for n in self.names])
            yield Static("↑↓ try   Enter keep   Esc go back", id="keys")

    @staticmethod
    def _label(name: str) -> Text:
        from .theme import NOTES, PALETTES

        p = PALETTES[name]
        t = Text()
        for token in ("base", "keyword", "string", "callable", "accent"):
            t.append("██", style=Style(color=p[token]))
        t.append(f"  {name:<10}", style=Style(color=C.text))
        t.append(NOTES.get(name, ""), style=C.muted)
        return t

    def on_mount(self) -> None:
        options = self.query_one(OptionList)
        options.highlighted = self.names.index(self.current) if self.current in self.names else 0
        options.focus()

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        name = self.names[event.option_index]
        self.preview(name)
        # the labels were drawn with the old palette's text colour
        options = self.query_one(OptionList)
        for i, n in enumerate(self.names):
            options.replace_option_prompt_at_index(i, self._label(n))
        self.query_one("#title", Static).update(Text("Theme", style=Style(color=C.text, bold=True)))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.names[event.option_index])

    def action_cancel(self) -> None:
        self.dismiss(None)


class EffectsScreen(ModalScreen[list[str] | None]):
    """Tick the visual effects you want. Space toggles, Enter keeps."""

    DEFAULT_CSS = """
    EffectsScreen > Vertical { width: 56; max-width: 92%; height: auto; margin-top: 3; background: $c-surface; padding: 1 2; }
    EffectsScreen { align: center top; }
    EffectsScreen SelectionList, EffectsScreen SelectionList:focus { border: none; background: $c-surface; height: auto; padding: 0; }
    EffectsScreen #keys { color: $c-faint; height: 1; margin-top: 1; }
    """
    BINDINGS = [Binding("escape", "cancel", show=False), Binding("enter", "keep", show=False, priority=True)]

    def __init__(self, names: dict[str, str], current: dict[str, bool]) -> None:
        super().__init__()
        self.names = names
        self.current = current

    def compose(self) -> ComposeResult:
        from textual.widgets import SelectionList

        with Vertical():
            yield Static(Text("Effects", style=Style(color=C.text, bold=True)))
            yield SelectionList[str](
                *[(label, key, self.current.get(key, True)) for key, label in self.names.items()]
            )
            yield Static("Space switch   Enter keep   Esc go back", id="keys")

    def on_mount(self) -> None:
        from textual.widgets import SelectionList

        self.query_one(SelectionList).focus()

    def action_keep(self) -> None:
        from textual.widgets import SelectionList

        self.dismiss(list(self.query_one(SelectionList).selected))

    def action_cancel(self) -> None:
        self.dismiss(None)


LOGO = "█▀█ █▄█ █▀█ █▀█ ▄▀█ ▀▄▀ █ █▀\n█▀▀  █  █▀▀ █▀▄ █▀█ █ █ █ ▄█"


class StartScreen(ModalScreen[str | None]):
    """Shown when pypraxis opens without a file: recent files, your streak, the main keys."""

    DEFAULT_CSS = """
    StartScreen { align: center middle; }
    StartScreen > Vertical { width: 60; max-width: 94%; height: auto; background: $c-surface; padding: 1 3; }
    StartScreen #logo { width: 100%; content-align: center middle; margin-bottom: 1; }
    StartScreen OptionList, StartScreen OptionList:focus { border: none; background: $c-surface; height: auto; max-height: 10; padding: 0; }
    StartScreen OptionList > .option-list--option-highlighted { background: $c-overlay; }
    StartScreen #streak, StartScreen #keys { width: 100%; content-align: center middle; margin-top: 1; }
    """
    BINDINGS = [
        Binding("escape", "close", show=False),
        Binding("ctrl+n", "new", show=False, priority=True),
    ]

    def __init__(self, recent: list[Path], summary) -> None:
        super().__init__()
        self.recent = recent
        self.summary = summary

    def compose(self) -> ComposeResult:
        from .theme import heat_shades
        from .stats import level

        logo = Text(LOGO, style=Style(color=C.accent, bold=True), justify="center")
        logo.append("\na calm place to write Python", style=Style(color=C.muted, bold=False))
        options = []
        for path in self.recent:
            t = Text(no_wrap=True, overflow="ellipsis")
            t.append(f"{path.name[:24]:<26}", style=C.callable)
            folder = short(path.parent)
            t.append(folder if len(folder) <= 26 else "…" + folder[-25:], style=C.muted)
            options.append(Option(t, id=str(path)))
        new = Text("+ new file", style=C.text)
        new.append("   Ctrl+N", style=C.faint)
        options.append(Option(new, id="new"))
        shades = heat_shades()
        streak = Text(justify="center")
        days = [runs for week in zip(*self.summary.heat, strict=False) for runs in week][-28:]
        for runs in days:
            streak.append("■", style=Style(color=shades[level(runs)]))
        n = self.summary.streak
        streak.append(f"\n{n}-day streak" if n else "\nrun something today to start a streak", style=C.muted)
        with Vertical():
            yield Static(logo, id="logo")
            yield OptionList(*options)
            yield Static(streak, id="streak")
            yield Static(
                Text("Enter open   Ctrl+P find a file   Esc start writing", style=C.faint), id="keys"
            )

    def on_mount(self) -> None:
        self.query_one(OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    def action_new(self) -> None:
        self.dismiss("new")

    def action_close(self) -> None:
        self.dismiss(None)


class SurroundScreen(ModalScreen[int | None]):
    """Pick the block (if, for, try, ...) to put the selected lines in."""

    DEFAULT_CSS = """
    SurroundScreen { align: center top; }
    SurroundScreen > Vertical { width: 52; max-width: 92%; height: auto; margin-top: 3; background: $c-surface; padding: 1 2; }
    SurroundScreen OptionList, SurroundScreen OptionList:focus { border: none; background: $c-surface; padding: 0; height: auto; }
    SurroundScreen OptionList > .option-list--option-highlighted { background: $c-overlay; }
    SurroundScreen #keys { color: $c-faint; height: 1; margin-top: 1; }
    """
    BINDINGS = [Binding("escape", "cancel", show=False)]

    def compose(self) -> ComposeResult:
        from .edits import BLOCKS

        with Vertical():
            yield Static(Text("Surround the selected lines with", style=Style(color=C.text, bold=True)))
            options = []
            for label, header, _placeholder, after in BLOCKS:
                t = Text()
                t.append(f"{label:<7}", style=Style(color=C.keyword, bold=True))
                t.append(header + ("  …  " + after[0] if after else ""), style=C.muted)
                options.append(Option(t))
            yield OptionList(*options)
            yield Static("↑↓ choose   Enter wrap   Esc go back", id="keys")

    def on_mount(self) -> None:
        self.query_one(OptionList).focus()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option_index)

    def action_cancel(self) -> None:
        self.dismiss(None)
