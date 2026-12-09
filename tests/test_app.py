"""Drive the real app headless with Textual's pilot."""

import sys
from pathlib import Path

import pytest

from textual.widgets import Input

from pypraxis.app import Pypraxis


@pytest.fixture(autouse=True)
def isolated_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    (tmp_path / "ruff.toml").write_text("")


async def _type(pilot, text: str) -> None:
    for ch in text:
        await pilot.press({"\n": "enter", " ": "space", "(": "left_parenthesis"}.get(ch, ch))


async def test_auto_indent_and_pairs(tmp_path: Path) -> None:
    app = Pypraxis(path=tmp_path / "a.py", python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await _type(pilot, "def f(x):\nreturn [x")
        assert app.editor.text == "def f(x):\n    return [x]"
        await pilot.press("]")  # types over the auto-inserted closer
        assert app.editor.text == "def f(x):\n    return [x]"
        await pilot.press("enter")
        assert app.editor.text.endswith("return [x]\n")  # dedent after return
        assert app.editor.cursor_location == (2, 0)


async def test_smart_backspace_and_comment(tmp_path: Path) -> None:
    app = Pypraxis(path=tmp_path / "a.py", python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await _type(pilot, "if True:\n")
        assert app.editor.text == "if True:\n    "
        await pilot.press("backspace")
        assert app.editor.text == "if True:\n"
        await _type(pilot, "x = 1")
        await pilot.press("ctrl+underscore")
        assert app.editor.text == "if True:\n# x = 1"
        await pilot.press("ctrl+underscore")
        assert app.editor.text == "if True:\nx = 1"


async def test_run_error_and_jump(tmp_path: Path) -> None:
    script = tmp_path / "people.py"
    script.write_text('people = [{"name": "Ada"}]\nfor p in people:\n    print(p["agee"])\n')
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("ctrl+r")
        for _ in range(100):
            await pilot.pause(0.05)
            if app.current and app.current.finished and app.last_run:
                break
        assert app.last_run and app.last_run[0] == 1
        lines = [t.plain for t in app.output.lines]
        assert "× KeyError: 'agee'" in lines
        assert app.error_jump == 3
        await pilot.press("ctrl+e")
        assert app.editor.cursor_location == (2, 4)


async def test_autosave_on_run(tmp_path: Path) -> None:
    script = tmp_path / "s.py"
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await _type(pilot, 'print("hi")')
        await pilot.press("ctrl+r")
        for _ in range(100):
            await pilot.pause(0.05)
            if app.last_run:
                break
        assert script.read_text() == 'print("hi")'
        assert [t.plain for t in app.output.lines][0] == "hi"


async def _wait(app, pilot) -> None:
    for _ in range(200):
        await pilot.pause(0.05)
        if app.current and app.current.finished and app._activity is None:
            break
    await pilot.pause(0.2)


async def test_watch_it_run(tmp_path: Path) -> None:
    script = tmp_path / "loop.py"
    script.write_text("total = 0\nfor n in [1, 2, 3]:\n    total += n\nprint(total)\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("f6")
        await _wait(app, pilot)
        view = app.query_one("TraceView")
        assert view.has_class("show") and view.trace and len(view.trace.steps) == 9
        assert app.editor.trace_line == 0
        await pilot.press("right", "right")
        assert app.editor.trace_line == 2 and view.index == 2
        await pilot.press("end")
        assert view.index == 8
        await pilot.press("escape")
        assert not view.has_class("show") and app.output.display
        assert app.editor.trace_line is None


async def test_tests_panel(tmp_path: Path) -> None:
    script = tmp_path / "t.py"
    script.write_text("def test_a():\n    assert 1 == 1\n\ndef test_b():\n    assert [1] == [2]\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("ctrl+t")
        await _wait(app, pilot)
        lines = [t.plain for t in app.output.lines]
        assert "● test_a" in lines and "× test_b" in lines
        assert any("expected  [2]" in line for line in lines)
        assert app.error_jump == 5
        assert "1 passed" in app._note.plain


async def test_progress_screen_opens(tmp_path: Path) -> None:
    app = Pypraxis(path=tmp_path / "p.py", python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("ctrl+g")
        await pilot.pause(0.2)
        assert type(app.screen).__name__ == "ProgressScreen"
        await pilot.press("escape")
        assert type(app.screen).__name__ != "ProgressScreen"


async def test_tabs_keep_their_own_text_cursor_and_undo(tmp_path: Path) -> None:
    a, b = tmp_path / "a.py", tmp_path / "b.py"
    a.write_text("x = 1\n")
    b.write_text("y = 2\n")
    app = Pypraxis(path=a, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        app.open_file(b)
        await pilot.pause()
        assert [t.path.name for t in app.tabs] == ["a.py", "b.py"] and app.active == 1
        app.editor.move_cursor((0, 5))
        await pilot.press("9")
        assert app.editor.text == "y = 29\n"
        await pilot.press("alt+left")
        assert app.file_path == a.resolve() and app.editor.text == "x = 1\n"
        assert b.read_text() == "y = 29\n"  # saved when switching away
        await pilot.press("alt+right")
        assert app.editor.text == "y = 29\n" and app.editor.cursor_location == (0, 6)
        await pilot.press("ctrl+z")
        assert app.editor.text == "y = 2\n"  # undo history survived the switch
        app.open_file(a)  # already open: just focuses it, no duplicate tab
        assert len(app.tabs) == 2 and app.active == 0


async def test_close_tab_and_click_tab(tmp_path: Path) -> None:
    files = [tmp_path / f"f{i}.py" for i in range(3)]
    for f in files:
        f.write_text(f"# {f.name}\n")
    app = Pypraxis(path=files[0], python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        app.open_file(files[1])
        app.open_file(files[2])
        await pilot.pause()
        await pilot.press("alt+1")
        assert app.active == 0
        bar = app.query_one("TabBar")
        x0, _, index, _ = next(h for h in bar.hits if h[2] == 2 and not h[3])
        await pilot.click("#tabline", offset=(x0 + 2, 0))
        assert app.active == 2
        await pilot.press("ctrl+w")
        assert [t.path.name for t in app.tabs] == ["f0.py", "f1.py"] and app.active == 1
        await pilot.press("ctrl+w", "ctrl+w")
        assert len(app.tabs) == 1 and "scratch" in str(app.file_path)  # never zero tabs


async def test_open_tabs_come_back_next_time(tmp_path: Path) -> None:
    a, b = tmp_path / "a.py", tmp_path / "b.py"
    a.write_text("")
    b.write_text("")
    app = Pypraxis(path=a, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        app.open_file(b)
        await pilot.press("alt+left")
    again = Pypraxis(python=sys.executable)
    async with again.run_test(size=(120, 30)):
        assert [t.path.name for t in again.tabs] == ["a.py", "b.py"]
        assert again.file_path == a.resolve()


async def test_select_and_copy_output(tmp_path: Path) -> None:
    from textual.geometry import Offset
    from textual.selection import Selection

    script = tmp_path / "out.py"
    script.write_text('print("first line")\nprint("second " + "x" * 80)\nprint("third")\n')
    app = Pypraxis(path=script, python=sys.executable)
    copied: list[str] = []
    app.copy_to_clipboard = copied.append  # type: ignore[method-assign]
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("ctrl+r")
        await _wait(app, pilot)
        out = app.output
        # select from the start of line 1 to the end of the wrapped second line
        last_piece = max(i for i, (logical, _) in enumerate(out._wrapped) if logical == 1)
        app.screen.selections = {
            out: Selection(Offset(0, 0), Offset(len(out._wrapped[last_piece][1]), last_piece))
        }
        assert app.screen.get_selected_text() == "first line\nsecond " + "x" * 80
        await pilot.press("ctrl+c")
        assert copied == ["first line\nsecond " + "x" * 80]
        app.action_copy_output()
        assert copied[-1] == "first line\nsecond " + "x" * 80 + "\nthird"


async def _settle(pilot, n: int = 3) -> None:
    for _ in range(n):
        await pilot.pause(0.05)


async def test_select_all_and_delete_many_lines(tmp_path: Path) -> None:
    script = tmp_path / "s.py"
    script.write_text("a = 1\nb = 2\nc = 3\nd = 4\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        editor = app.editor
        editor.move_cursor((1, 2))
        await pilot.press("shift+down")  # selection touches lines 2 and 3
        await pilot.press("ctrl+shift+k")
        assert editor.text == "a = 1\nd = 4\n"
        await pilot.press("ctrl+a")
        assert editor.selected_text == editor.text
        await pilot.press("backspace")
        assert editor.text == ""


async def test_fold_hides_block_and_cursor_skips_it(tmp_path: Path) -> None:
    script = tmp_path / "f.py"
    script.write_text("x = 1\nif x:\n    y = 2\n    z = 3\nprint(x)\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        editor = app.editor
        editor.move_cursor((2, 4))
        await pilot.press("f9")
        assert editor.folds == {1: 3} and editor.cursor_location[0] == 1
        assert editor.wrapped_document.height == 4  # rows 0, 1, 4 and the empty last line
        await pilot.press("down")
        assert editor.cursor_location[0] == 4  # jumped over the folded lines
        await pilot.press("up")
        assert editor.cursor_location[0] == 1
        await pilot.press("end", "space")  # typing on the header keeps the fold
        assert editor.folds == {1: 3}
        await pilot.press("f9")
        assert editor.folds == {} and editor.wrapped_document.height == 6
        editor.fold_all()
        assert editor.folds == {1: 3}
        editor.move_cursor((3, 0))  # jumping into a folded block opens it
        assert editor.folds == {}


async def test_snippet_and_tab_stops(tmp_path: Path) -> None:
    app = Pypraxis(path=tmp_path / "s.py", python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await _type(pilot, "for")
        await pilot.press("tab")
        editor = app.editor
        assert editor.text == "for item in items:\n    pass"
        assert editor.selected_text == "item"
        await _type(pilot, "n")
        await pilot.press("tab")
        assert editor.selected_text == "items"
        await _type(pilot, "nums")
        await pilot.press("tab")
        assert editor.selected_text == "pass"
        assert editor.text == "for n in nums:\n    pass"


async def test_move_lines(tmp_path: Path) -> None:
    script = tmp_path / "m.py"
    script.write_text("one\ntwo\nthree\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        app.editor.move_cursor((0, 1))
        await pilot.press("alt+down")
        assert app.editor.text == "two\none\nthree\n" and app.editor.cursor_location == (1, 1)
        await pilot.press("alt+up")
        assert app.editor.text == "one\ntwo\nthree\n"


async def test_new_file_save_as_and_rename(tmp_path: Path) -> None:
    a = tmp_path / "a.py"
    a.write_text("")
    app = Pypraxis(path=a, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("ctrl+n")
        await _settle(pilot)
        await _type(pilot, "week2/loops")
        await pilot.press("enter")
        await _settle(pilot)
        made = tmp_path / "week2" / "loops.py"
        assert made.is_file() and app.file_path == made.resolve()
        app.action_rename_file()
        await _settle(pilot)
        field = app.screen.query_one(Input)
        field.value = "for_loops.py"
        await pilot.press("enter")
        await _settle(pilot)
        assert not made.exists() and app.file_path == (tmp_path / "week2" / "for_loops.py").resolve()
        # a scratch file: Ctrl+S asks for a name and moves it next to your files
        app.action_new_scratch()
        await _settle(pilot)
        scratch = app.file_path
        await _type(pilot, "x = 1")
        await pilot.press("ctrl+s")
        await _settle(pilot)
        await _type(pilot, "keep")
        await pilot.press("enter")
        await _settle(pilot)
        kept = tmp_path / "week2" / "keep.py"
        assert kept.read_text() == "x = 1" and app.file_path == kept.resolve()
        assert not scratch.exists()


async def test_outline_and_go_to_line(tmp_path: Path) -> None:
    script = tmp_path / "o.py"
    script.write_text("def add(a, b):\n    return a + b\n\nclass Cat:\n    def meow(self):\n        pass\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("ctrl+o")
        await _settle(pilot)
        await _type(pilot, "meow")
        await pilot.press("enter")
        await _settle(pilot)
        assert app.editor.cursor_location == (4, 4)
        await pilot.press("ctrl+o")
        await _settle(pilot)
        await _type(pilot, ":2")
        await pilot.press("enter")
        await _settle(pilot)
        assert app.editor.cursor_location == (1, 4)


async def test_find_and_replace(tmp_path: Path) -> None:
    script = tmp_path / "r.py"
    script.write_text("cat = 1\nprint(cat)\nconcat = cat\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("ctrl+f")
        await _settle(pilot)
        await _type(pilot, "cat")
        await _settle(pilot)
        editor = app.editor
        assert len(editor.matches) == 4 and editor.selected_text == "cat"
        await pilot.press("enter")
        assert editor.match_index == 1 and editor.cursor_location == (1, 9)
        app.query_one("#replace", Input).value = "dog"
        app.action_replace_all()
        await _settle(pilot)
        assert editor.text == "dog = 1\nprint(dog)\ncondog = dog\n"
        await pilot.press("escape")
        assert not app.query_one("FindBar").has_class("show") and editor.has_focus


async def test_rename_variable_only_as_a_name(tmp_path: Path) -> None:
    script = tmp_path / "v.py"
    script.write_text('n = 1\nprint("n is", n)  # n\nnn = n + 1\n')
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        app.editor.move_cursor((0, 0))
        await pilot.press("f2")
        await _settle(pilot)
        app.screen.query_one(Input).value = "count"
        await pilot.press("enter")
        await _settle(pilot)
        assert app.editor.text == 'count = 1\nprint("n is", count)  # n\nnn = count + 1\n'


async def test_explain_word_and_go_to_definition(tmp_path: Path) -> None:
    script = tmp_path / "h.py"
    script.write_text("def double(x):\n    return x * 2\n\nprint(double(3))\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        for _ in range(200):  # wait for the completion process
            await pilot.pause(0.05)
            if app.completion.alive and app.completion.python:
                break
        app.editor.move_cursor((3, 2))
        await pilot.press("f1")
        for _ in range(100):
            await pilot.pause(0.05)
            if type(app.screen).__name__ == "HelpCard":
                break
        assert type(app.screen).__name__ == "HelpCard"
        assert "Shows values" in app.screen.body.plain
        await pilot.press("escape")
        app.editor.move_cursor((3, 8))
        await pilot.press("f12")
        for _ in range(100):
            await pilot.pause(0.05)
            if app.editor.cursor_location[0] == 0:
                break
        assert app.editor.cursor_location == (0, 4)
        await pilot.press("shift+f12")
        assert app.editor.cursor_location == (3, 8)


async def test_files_sidebar(tmp_path: Path) -> None:
    a = tmp_path / "a.py"
    a.write_text("")
    (tmp_path / "b.py").write_text("print(2)\n")
    app = Pypraxis(path=a, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("alt+e")
        await _settle(pilot, 6)
        tree = app.query_one("FileTree")
        assert tree.has_focus
        names = [n.label.plain for n in tree.root.children]
        assert "b.py" in names and "ruff.toml" in names


async def test_hide_output_and_running_brings_it_back(tmp_path: Path) -> None:
    script = tmp_path / "o.py"
    script.write_text('print("hi")\n')
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        col = app.query_one("#output-col")
        editor_width = app.query_one("#editor-col").size.width
        await pilot.press("ctrl+j")
        await _settle(pilot)
        assert not col.display and app.query_one("#editor-col").size.width > editor_width
        await pilot.press("ctrl+r")
        await _wait(app, pilot)
        assert col.display


async def test_room_below_code_and_go_to_missing_line(tmp_path: Path) -> None:
    script = tmp_path / "e.py"
    script.write_text("x = 1\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        editor = app.editor
        await pilot.click("#editor", offset=(10, 12))  # empty space under the code
        assert editor.cursor_location == (12, 0) and editor.document.line_count == 13
        await _type(pilot, "y = 2")
        app.save()
        assert script.read_text() == "x = 1\n" + "\n" * 11 + "y = 2"
        await pilot.press("ctrl+z")
        app.save()
        assert script.read_text() == "x = 1\n"  # empty lines below the code are never written
        await pilot.press("ctrl+o")
        await _settle(pilot)
        await _type(pilot, ":40")
        await pilot.press("enter")
        await _settle(pilot)
        assert editor.cursor_location == (39, 0)


async def test_full_ruff_message_on_f1(tmp_path: Path) -> None:
    script = tmp_path / "w.py"
    script.write_text("import os\nprint(1)\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        for _ in range(100):
            await pilot.pause(0.05)
            if app.diags:
                break
        assert "F401" in [d.code for d in app.diags]
        app.editor.move_cursor((0, 3))
        await pilot.press("f1")
        for _ in range(100):
            await pilot.pause(0.05)
            if type(app.screen).__name__ == "HelpCard":
                break
        card = app.screen
        assert type(card).__name__ == "HelpCard"
        text = "".join(r.plain for r in card.body.renderables if hasattr(r, "plain"))
        assert "F401" in text and "`os` imported but unused" in text and "import os" in text
        assert any(type(r).__name__ == "Markdown" for r in card.body.renderables)  # ruff's own explanation
        await pilot.press("down")
        assert type(app.screen).__name__ == "HelpCard"  # arrows scroll, they don't close
        await pilot.press("escape")
        assert type(app.screen).__name__ != "HelpCard"


async def test_git_panel_init_commit_push(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil
    import subprocess

    if not shutil.which("git"):
        pytest.skip("git not installed")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))  # no name/email set yet
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    project = tmp_path / "proj"
    project.mkdir()
    script = project / "main.py"
    script.write_text('print("hi")\n')
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)  # noqa: ASYNC221
    app = Pypraxis(path=script, python=sys.executable)

    async def until(check) -> None:
        for _ in range(200):
            await pilot.pause(0.05)
            if check():
                return
        raise AssertionError("timed out")

    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.press("alt+g")
        await until(lambda: type(app.screen).__name__ == "GitScreen" and app.screen.st is not None)
        panel = app.screen
        assert panel.st.root is None
        await pilot.press("enter")  # start a repository
        await until(lambda: panel.st and panel.st.root is not None and not panel.busy)
        assert (project / ".gitignore").read_text().startswith("# Python")
        assert {p for _, p in panel.st.changes} == {".gitignore", "main.py"}
        await _type(pilot, "first")
        await pilot.press("enter")
        await until(lambda: type(app.screen).__name__ == "TextPrompt")  # who are you?
        app.screen.query_one(Input).value = "Ada"
        await pilot.press("enter")
        await until(lambda: type(app.screen).__name__ == "TextPrompt" and "email" in app.screen._title)
        app.screen.query_one(Input).value = "ada@example.com"
        await pilot.press("enter")
        await until(lambda: app.screen is panel and not panel.busy and panel.st.commits == 1)
        assert panel.st.changes == []
        await pilot.press("alt+r")
        await until(lambda: type(app.screen).__name__ == "TextPrompt")
        app.screen.query_one(Input).value = str(remote)
        await pilot.press("enter")
        await until(lambda: app.screen is panel and not panel.busy and panel.st.remote)
        await pilot.press("alt+p")
        await until(lambda: not panel.busy and panel.st.upstream)
        log = subprocess.run(  # noqa: ASYNC221
            ["git", "--git-dir", str(remote), "log", "--oneline", "--all"], capture_output=True, text=True
        )
        assert "first" in log.stdout
        await pilot.press("escape")
        await until(lambda: app.git_status is not None and app.git_status.root is not None)


async def test_bring_back_a_committed_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil
    import subprocess

    if not shutil.which("git"):
        pytest.skip("git not installed")
    for key, value in (("GIT_AUTHOR_NAME", "A"), ("GIT_AUTHOR_EMAIL", "a@b.c")):
        monkeypatch.setenv(key, value)
        monkeypatch.setenv(key.replace("AUTHOR", "COMMITTER"), value)
    project = tmp_path / "p"
    (project / "src").mkdir(parents=True)
    script = project / "src" / "game.py"

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=project, check=True, capture_output=True)

    git("init", "-q")
    script.write_text("hp = 10\n")
    git("add", "-A")
    git("commit", "-qm", "first")
    script.write_text("hp = 20\n")
    git("commit", "-qam", "second")
    script.write_text("oops\n")  # edited, saved, closed: the committed versions are what's left
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("alt+h")
        for _ in range(100):
            await pilot.pause(0.05)
            if type(app.screen).__name__ == "HistoryScreen":
                break
        screen = app.screen
        assert [v.message for v in screen.versions] == ["second", "first"]
        await pilot.press("down", "enter")
        for _ in range(100):
            await pilot.pause(0.05)
            if app.editor.text == "hp = 10\n":
                break
        assert app.editor.text == "hp = 10\n"
        await pilot.press("ctrl+z")
        assert app.editor.text == "oops\n"


async def test_value_suggestions_from_the_library(tmp_path: Path) -> None:
    script = tmp_path / "v.py"
    script.write_text('from rich.panel import Panel\n\nPanel.fit("hi")\n')
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        for _ in range(600):  # first Jedi load of rich is slow on CI
            await pilot.pause(0.05)
            if app.completion.alive and app.completion.python:
                break
        app.editor.move_cursor((2, 14))
        await _type(pilot, ", box=")
        for _ in range(600):  # first Jedi load of rich is slow on CI
            await pilot.pause(0.05)
            if app._comp_view:
                break
        names = [i["name"] for i in app._comp_view]
        assert names[0] == "box.ROUNDED"  # the default, written the way your file needs it
        await _type(pilot, "hea")
        assert app._comp_view[0]["name"].startswith("box.HEAVY")
        await pilot.press("tab")
        assert app.editor.text.startswith("from rich.panel import Panel\nfrom rich import box\n")
        assert 'Panel.fit("hi", box=box.HEAVY' in app.editor.text
        await _type(pilot, ", border_style=")
        await pilot.press("quotation_mark")
        for _ in range(600):  # first Jedi load of rich is slow on CI
            await pilot.pause(0.05)
            if app._comp_view:
                break
        await _type(pilot, "re")
        assert app._comp_view[0]["name"] == '"red"'
        await pilot.press("enter")
        assert 'border_style="red")' in app.editor.text
        assert app.editor.text.count("from rich import box") == 1


async def test_cursor_is_drawn_below_a_fold(tmp_path: Path) -> None:
    body = "".join(f"    def m{i}(self):\n        pass\n" for i in range(7))
    script = tmp_path / "c.py"
    script.write_text("class Creature:\n" + body + "\n#Mages\nclass Mage(Creature):\n    pass\n")
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(100, 30)) as pilot:
        ed = app.editor
        await pilot.click(ed, offset=(0, 0))  # fold Creature
        assert ed.folds
        cursor_style = ed._theme.cursor_style

        def cursor_drawn_on(y: int) -> bool:
            return any(seg.style and seg.style.bgcolor == cursor_style.bgcolor for seg in ed.render_line(y))

        for y in (2, 3, 2, 3):  # click back and forth under the fold
            await pilot.click(ed, offset=(10, y))
            await pilot.pause()
            assert cursor_drawn_on(y)
            assert not cursor_drawn_on(5 - y)


async def test_theme_picker_previews_and_keeps(tmp_path: Path) -> None:
    app = Pypraxis(path=tmp_path / "t.py", python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        from pypraxis.theme import C

        assert C.name == "Paper"  # the default
        app.action_pick_theme()
        await pilot.pause()
        await pilot.press("down")  # Sumi: previewed at once
        assert app.editor.theme == "pypraxis-sumi"
        await pilot.press("escape")  # back to what it was
        assert C.name == "Paper" and app.editor.theme == "pypraxis-paper"
        app.action_pick_theme()
        await pilot.pause()
        await pilot.press("down", "down", "enter")
        assert C.name == "Midnight" and app.session.theme == "Midnight"
    from pypraxis.theme import apply

    apply("Paper")


async def test_deleting_a_closing_quote_with_rainbow_brackets(tmp_path: Path) -> None:
    script = tmp_path / "p.py"
    script.write_text('Path.absolute(self="")\n')
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(100, 20)) as pilot:
        await pilot.pause(0.2)
        ed = app.editor
        ed.move_cursor((0, 21))
        await pilot.press("backspace")  # crashed: the bracket cache still had ) at column 21
        await pilot.press("backspace", "backspace")
        await pilot.press("ctrl+z")
        await pilot.pause(0.1)
        assert app.is_running and ed.document[0].startswith("Path.absolute(")


async def test_effects_draw_and_switch_off(tmp_path: Path) -> None:
    script = tmp_path / "fx.py"
    script.write_text("def f(x):\n    return [(x)]\n" + "".join(f"y{i} = {i}\n" for i in range(40)))
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(100, 20)) as pilot:
        await pilot.pause(0.3)
        ed = app.editor
        from pypraxis.theme import C

        def colours(y: int) -> set:
            return {str(s.style.color.name) for s in ed.render_line(y) if s.style and s.style.color}

        assert C.brackets[1].lower() in colours(1)  # [ is one level deep
        ed.set_git_base(script.read_text().replace("return [(x)]", "return x"))
        assert ed.changes == {1: "change"}
        assert any(s.text == "▎" for s in ed.render_line(1))
        ed.move_cursor((1, 6))
        await pilot.press("f11")
        assert ed.focus_mode and app.screen.has_class("no-output")
        dimmed = [s for s in ed.render_line(5) if s.text.strip() and s.style.color]
        assert all(s.style.color.name.lower() == C.faint.lower() for s in dimmed[1:])
        await pilot.press("f11")
        assert not app.screen.has_class("no-output")
        app.session.effects = {"rainbow": False}
        app.apply_effects()
        assert C.brackets[1].lower() not in colours(1)


async def test_glass_leaves_the_editor_unpainted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = tmp_path / "g.py"
    script.write_text("x = 1\n")
    from pypraxis.theme import C

    monkeypatch.setenv("PYPRAXIS_GLASS", "1")
    app = Pypraxis(path=script, python=sys.executable)
    try:
        async with app.run_test(size=(100, 20)) as pilot:
            await pilot.pause(0.2)
            assert app.ansi_color and app.screen.has_class("glass")
            assert app.editor._theme.base_style.bgcolor.is_default  # type: ignore[union-attr]
            app.session.effects = {"glass": False}
            app.apply_effects()
            assert not app.ansi_color and not app.screen.has_class("glass")
    finally:
        C.glass = False


async def test_scrollbar_map_click_jumps(tmp_path: Path) -> None:
    script = tmp_path / "m.py"
    script.write_text("".join(f"y{i} = {i}\n" for i in range(100)))
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(100, 20)) as pilot:
        await pilot.pause(0.2)
        ed = app.editor
        ed.matches = [(80, 0, 2)]
        ed._map_cache = None
        height = ed.scrollable_content_region.height
        mark_y = 80 * height // ed.document.line_count
        assert any(s.text == "▐" for s in ed.render_line(mark_y))
        await pilot.click(ed, offset=(ed.scrollable_content_region.width - 1, mark_y))
        await pilot.pause(0.1)
        assert ed.cursor_location == (80, 0)


async def test_start_screen_opens_a_recent_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    older = tmp_path / "older.py"
    older.write_text("print('old')\n")
    from pypraxis.paths import Session

    s = Session.load()
    s.recent = [str(older)]
    s.save()
    app = Pypraxis(path=None, python=sys.executable)
    async with app.run_test(size=(100, 30)) as pilot:
        for _ in range(40):
            await pilot.pause(0.05)
            if type(app.screen).__name__ == "StartScreen":
                break
        assert type(app.screen).__name__ == "StartScreen"
        await pilot.press("enter")  # first entry: the recent file
        await pilot.pause()
        assert app.file_path == older
        assert app.session.recent[0] == str(older)


async def test_typing_helpers_in_the_editor(tmp_path: Path) -> None:
    from textual import events
    from textual.widgets.text_area import Selection

    script = tmp_path / "q.py"
    script.write_text('print"hello"\nname = "Ada"\nx = 1\ny = 2\n')
    app = Pypraxis(path=script, python=sys.executable)
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause(0.2)
        ed = app.editor
        # ( in front of text wraps it in the call
        ed.move_cursor((0, 5))
        await pilot.press("left_parenthesis")
        assert ed.document[0] == 'print("hello")' and ed.cursor_location == (0, 6)
        # { inside a plain string makes it an f-string
        ed.move_cursor((0, 12))
        await pilot.press("space", "left_curly_bracket")
        assert ed.document[0] == 'print(f"hello {}")' and ed.cursor_location == (0, 15)
        # Tab indents the selected lines and keeps them selected; Shift+Tab undoes it
        ed.selection = Selection((2, 0), (3, 5))
        await pilot.press("tab")
        assert ed.document[2] == "    x = 1" and ed.document[3] == "    y = 2"
        assert ed.selection == Selection((2, 0), (3, 9))
        await pilot.press("shift+tab")
        assert ed.document[2] == "x = 1" and ed.document[3] == "y = 2"
        # surround with: the lines go under an if and "condition" is selected to type over
        ed.selection = Selection((2, 0), (3, 5))
        app.action_surround()
        await pilot.pause(0.1)
        await pilot.press("enter")
        await pilot.pause(0.1)
        assert ed.document.lines[2:5] == ["if condition:", "    x = 1", "    y = 2"]
        assert ed.selected_text == "condition"
        # a paste takes the indent of where it lands
        ed.move_cursor((5, 0))
        ed.insert("    ")
        ed.post_message(events.Paste("        for i in r:\n            print(i)"))
        await pilot.pause(0.1)
        assert ed.document.lines[5:7] == ["    for i in r:", "        print(i)"]
