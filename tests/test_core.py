import asyncio
import sys
from pathlib import Path

import pytest

from pypraxis import env, lint, tracebacks
from pypraxis.runner import Run


def test_parse_key_error(tmp_path: Path) -> None:
    script = tmp_path / "people.py"
    raw = (
        "Traceback (most recent call last):\n"
        f'  File "{script}", line 13, in <module>\n'
        '    print(person["name"], person["agee"])\n'
        "                          ~~~~~~^^^^^^^^\n"
        "KeyError: 'agee'\n"
    )
    err = tracebacks.parse(raw)
    assert err is not None
    assert err.exception == "KeyError: 'agee'"
    assert err.frames[0].line == 13
    assert err.frames[0].code[1].strip().startswith("~")
    script.write_text("x")
    assert tracebacks.jump_target(err, script) == 13


def test_parse_syntax_error(tmp_path: Path) -> None:
    script = tmp_path / "a.py"
    raw = f'  File "{script}", line 3\n    print("hi"\n         ^\nSyntaxError: \'(\' was never closed\n'
    err = tracebacks.parse(raw)
    assert err is not None
    assert err.exception.startswith("SyntaxError")
    assert err.frames[0].line == 3 and err.frames[0].func is None


def test_parse_chained_keeps_last(tmp_path: Path) -> None:
    raw = (
        "Traceback (most recent call last):\n"
        '  File "a.py", line 1, in <module>\n'
        "KeyError: 'x'\n\n"
        "During handling of the above exception, another exception occurred:\n\n"
        "Traceback (most recent call last):\n"
        '  File "a.py", line 4, in <module>\n'
        "ValueError: boom\n"
    )
    err = tracebacks.parse(raw)
    assert err and err.exception == "ValueError: boom" and err.frames[-1].line == 4


def test_library_frames_are_not_user_frames(tmp_path: Path) -> None:
    script = tmp_path / "main.py"
    script.write_text("")
    user = tracebacks.Frame(str(script), 1, "<module>")
    lib = tracebacks.Frame("/x/site-packages/requests/api.py", 10, "get")
    assert tracebacks.is_user_frame(user, script)
    assert not tracebacks.is_user_frame(lib, script)


def test_finds_nearest_venv(tmp_path: Path) -> None:
    venv_python = tmp_path / ".venv" / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    venv_python.parent.mkdir(parents=True)
    venv_python.write_text("")
    sub = tmp_path / "pkg"
    sub.mkdir()
    found = env.find_interpreter(sub / "main.py")
    assert found.source == ".venv" and Path(found.executable) == venv_python


def test_override_wins(tmp_path: Path) -> None:
    assert env.find_interpreter(tmp_path / "a.py", "/custom/python").source == "config"


async def _run(script: Path, stdin: str | None = None, stop_after: float | None = None):
    chunks: list[tuple[str, str]] = []
    done: asyncio.Future = asyncio.get_running_loop().create_future()
    run = Run(
        sys.executable, script, lambda t, s: chunks.append((t, s)), lambda c, sec: done.set_result((c, sec))
    )
    await run.start()
    if stdin is not None:
        await asyncio.sleep(0.3)
        run.send_input(stdin)
    if stop_after is not None:
        await asyncio.sleep(stop_after)
        await run.stop()
    code, _ = await asyncio.wait_for(done, 15)
    out = "".join(t for t, s in chunks if s == "stdout")
    err = "".join(t for t, s in chunks if s == "stderr")
    return code, out, err


async def test_run_streams_output_and_input(tmp_path: Path) -> None:
    script = tmp_path / "hello.py"
    script.write_text('name = input("your name: ")\nprint(f"hello, {name}")\n')
    code, out, _ = await _run(script, stdin="Ada\n")
    assert code == 0
    assert out == "your name: hello, Ada\n"


async def test_run_reports_errors(tmp_path: Path) -> None:
    script = tmp_path / "bad.py"
    script.write_text("x = {}\nprint(x['nope'])\n")
    code, _, err = await _run(script)
    assert code == 1
    parsed = tracebacks.parse(err)
    assert parsed and parsed.exception == "KeyError: 'nope'"
    assert tracebacks.jump_target(parsed, script) == 2


async def test_stop_ends_a_busy_program(tmp_path: Path) -> None:
    script = tmp_path / "loop.py"
    script.write_text("import time\nwhile True:\n    time.sleep(0.05)\n")
    code, _, _ = await _run(script, stop_after=0.5)
    assert code != 0


async def test_lint_reports_undefined_name(tmp_path: Path) -> None:
    (tmp_path / "ruff.toml").write_text("")  # isolate from any user-level ruff config
    diags = await lint.check("print(undefined_thing)\n", tmp_path / "a.py")
    assert [(d.row, d.code, d.error) for d in diags] == [(0, "F821", True)]


async def test_format(tmp_path: Path) -> None:
    (tmp_path / "ruff.toml").write_text("")
    assert await lint.format_source("x=1\n", tmp_path / "a.py") == "x = 1\n"
    assert await lint.format_source("def (:\n", tmp_path / "a.py") is None


@pytest.mark.parametrize("source", ["import os\nos.path.joi", "import json\njson.lo"])
async def test_completion_worker(source: str, tmp_path: Path) -> None:
    from pypraxis.completion.client import CompletionClient

    client = CompletionClient()
    await client.start(sys.executable)
    try:
        lines = source.split("\n")
        items = await client.request(
            "complete",
            source=source,
            line=len(lines),
            col=len(lines[-1]),
            path=str(tmp_path / "a.py"),
            timeout=60,
        )
        names = [i["name"] for i in items]
        assert names and all(n.startswith(lines[-1].split(".")[-1]) for n in names[:2])
        doc = await client.request("doc", name=names[0], timeout=30)
        assert doc and (doc["signatures"] or doc["doc"])
    finally:
        await client.close()


def _plain_lines(log) -> list[str]:
    return [t.plain for t in log.lines]


def test_output_understands_colours_and_cursor_codes() -> None:
    from pypraxis.output import OutputLog

    log = OutputLog()
    log._rewrap_from = lambda i: None  # no screen in this test
    log._at_bottom = lambda: False
    log.write("\x1b[31mred\x1b[0m plain\n")
    first = log.lines[0]
    assert first.plain == "red plain"
    assert first.spans and first.spans[0].style.color.number == 1  # ANSI red
    log.write("half \x1b[3")  # a colour code cut between two reads
    log.write("2mgreen\x1b[0m\n")
    assert log.lines[1].plain == "half green"
    log.write("0%\r50%\r100%\n")
    assert log.lines[2].plain == "100%"
    log.write("bar 1\nbar 2")  # a live display redraws itself: up one line, erase, rewrite
    log.write("\r\x1b[2K\x1b[1A\x1b[2Kbar 3\nbar 4")
    assert _plain_lines(log)[3:] == ["bar 3", "bar 4"]
    log.write("\n\x1b]8;;https://example.com\x1b\\link\x1b]8;;\x1b\\\n")
    assert log.lines[5].plain == "link"
    log.write("\x1b[2J\x1b[Hfresh")
    assert _plain_lines(log) == ["fresh"]


def test_github_url_forms() -> None:
    from pypraxis.screens import github_url

    assert github_url("you/project") == "https://github.com/you/project.git"
    assert github_url("github.com/you/project") == "https://github.com/you/project.git"
    assert github_url("https://github.com/you/project/") == "https://github.com/you/project.git"
    assert github_url("git@github.com:you/project.git") == "git@github.com:you/project.git"


async def test_rich_colours_reach_the_output_pane(tmp_path: Path) -> None:
    """On Windows rich would take its old-console path through the pipe and drop colours."""
    import asyncio

    from pypraxis.runner import Run

    script = tmp_path / "colour.py"
    script.write_text('from rich import print\nprint("[red]red[/red]")\n')
    chunks: list[str] = []
    done = asyncio.Event()
    run = Run(sys.executable, script, lambda text, _: chunks.append(text), lambda *_: done.set(), columns=40)
    await run.start()
    await asyncio.wait_for(done.wait(), 30)
    out = "".join(chunks)
    assert "\x1b[31m" in out or "\x1b[38" in out, repr(out)


def test_values_mined_from_installed_rich() -> None:
    import rich.panel

    from pypraxis.completion import values

    items = values.suggest("box", "fit", rich.panel.__file__, "", "ROUNDED", None)
    assert items[0]["name"] == "box.ROUNDED" and items[0]["import"] == "from rich import box"
    assert "box.DOUBLE" in [i["name"] for i in items]
    styles = [i["name"] for i in values.suggest("border_style", "fit", rich.panel.__file__, "", None, None)]
    assert '"red"' in styles
    assert values.literal_values("Literal['left', 'center']") == ['"left"', '"center"']
    assert values.has_import("from rich import box, print\n", "from rich import box")
    assert not values.has_import("import rich\n", "from rich import box")


def test_settings_carry_over_from_pytobs(tmp_path, monkeypatch) -> None:
    from pypraxis import paths

    for var in ("XDG_DATA_HOME", "LOCALAPPDATA"):
        monkeypatch.setenv(var, str(tmp_path / "data"))
    for var in ("XDG_CONFIG_HOME", "APPDATA"):
        monkeypatch.setenv(var, str(tmp_path / "config"))
    (tmp_path / "data" / "pytobs").mkdir(parents=True)
    (tmp_path / "data" / "pytobs" / "stats.json").write_text("{}")
    (tmp_path / "config" / "pytobs").mkdir(parents=True)
    (tmp_path / "config" / "pytobs" / "config.toml").write_text("autosave = false\n")
    paths.migrate_from_pytobs()
    assert (paths.data_dir() / "stats.json").exists()
    assert paths.Config.load().autosave is False


def test_looks_helpers() -> None:
    from pypraxis.looks import bracket_depths, colour_spans, enclosing_blocks, line_changes

    lines = ["class K:", "    def a(self):", '        f(g[1], "(")  # (', "", "x = 1"]
    assert bracket_depths(lines, 4)[2] == [(9, 0), (11, 1), (13, 1), (19, 0)]  # strings and comments skipped
    assert enclosing_blocks(lines, 2) == [0, 1]
    assert enclosing_blocks(lines, 4) == []
    spans = colour_spans('Panel("[bold red]hi", border_style="blue", title="hello")')
    assert [(s, e) for s, e, _ in spans] == [(13, 16), (36, 40)]
    assert spans[0][2] == "ansi:1"  # rich's red: shown with the theme's red
    assert line_changes("a\nb\nc\n", "a\nB\nc\nd\n") == {1: "change", 3: "add"}


def test_typing_helpers() -> None:
    from pypraxis.edits import expression_end, needs_f_prefix, reindent_paste, string_start, surround

    def wrap(line: str) -> str:
        col = line.index("|")
        line = line.replace("|", "")
        end = expression_end(line, col)
        return line if end is None else line[:col] + "(" + line[col:end] + ")" + line[end:]

    assert wrap('print|"hello"') == 'print("hello")'
    assert wrap('print|"a, b", x') == 'print("a, b", x)'
    assert wrap("foo(len|items, 2)") == "foo(len(items), 2)"
    assert wrap("if len|items:") == "if len(items):"
    assert wrap("total = sum|nums  # all") == "total = sum(nums)  # all"
    assert wrap("print|x = 3") == "print(x) = 3"
    assert wrap("print|") == "print"
    assert wrap('print|"unfinished') == 'print"unfinished'
    assert wrap("print| x") == "print x"
    assert wrap("name|.upper()") == "name.upper()"

    assert string_start('x = "Hi ', 8) == 4
    assert string_start('x = "a" + ', 10) is None
    assert string_start("# say 'hi", 9) is None
    assert needs_f_prefix('x = "a', 4) and needs_f_prefix('r"a', 1)
    assert not needs_f_prefix('f"a', 1) and not needs_f_prefix('b"a', 1)

    code = "        if x:\n            y = 1\n        z = 2"
    assert reindent_paste(code, 4) == "if x:\n        y = 1\n    z = 2"
    assert reindent_paste("if x:\n            y = 1", 0) == "if x:\n    y = 1"  # copied mid-line
    assert reindent_paste("\tfor i in r:\n\t\tprint(i)\n", 0) == "for i in r:\n    print(i)\n"
    assert reindent_paste("one line", 8) == "one line"

    lines, at = surround(["    a = 1", "", "    print(a)"], "if condition:", [])
    assert at == 4 and lines == ["    if condition:", "        a = 1", "", "        print(a)"]
    lines, _ = surround(["x()"], "try:", ["except Exception as error:", "    print(error)"])
    assert lines == ["try:", "    x()", "except Exception as error:", "    print(error)"]
