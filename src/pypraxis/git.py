"""The few Git commands pypraxis needs: start a repository, see what changed, commit, push, pull."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .paths import IS_WINDOWS

_FLAGS = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WINDOWS else {}  # type: ignore[attr-defined]

GITIGNORE = """\
# Python
__pycache__/
*.py[cod]
*.egg-info/
build/
dist/

# virtual environments
.venv/
venv/
env/

# secrets: keep API keys out of Git
.env

# tool caches
.pytest_cache/
.ruff_cache/
.mypy_cache/
.ipynb_checkpoints/

# editors and systems
*.pypraxis-tmp
.vscode/
.idea/
.DS_Store
Thumbs.db
"""


@dataclass
class Result:
    code: int
    out: str

    @property
    def ok(self) -> bool:
        return self.code == 0


@dataclass
class Status:
    root: Path | None  # None: not a repository
    branch: str = ""
    remote: str = ""  # the URL of "origin"
    upstream: bool = False
    ahead: int = 0
    behind: int = 0
    changes: list[tuple[str, str]] = field(default_factory=list)  # (two-letter code, path)
    commits: int = 0


def git_bin() -> str | None:
    return shutil.which("git")


async def run(args: list[str], cwd: Path, strip: bool = True) -> Result:
    exe = git_bin()
    if not exe:
        return Result(127, "Git is not installed.")
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")  # never wait for a password prompt
    try:
        proc = await asyncio.create_subprocess_exec(
            exe,
            *args,
            cwd=str(cwd),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env,
            **_FLAGS,  # type: ignore[arg-type]
        )
        out, _ = await proc.communicate()
    except OSError as exc:
        return Result(1, str(exc))
    text = out.decode("utf-8", "replace")
    return Result(proc.returncode or 0, text.strip() if strip else text)


async def status(folder: Path) -> Status:
    top = await run(["rev-parse", "--show-toplevel"], folder)
    if not top.ok:
        return Status(root=None)
    root = Path(top.out.splitlines()[-1])
    st = Status(root=root)
    res = await run(["status", "--porcelain=v1", "--branch", "--untracked-files=all"], root)
    for line in res.out.splitlines():
        if line.startswith("## "):
            head = line[3:]
            if head.startswith("No commits yet on "):
                st.branch = head.removeprefix("No commits yet on ")
                continue
            branch, _, rest = head.partition("...")
            st.branch = branch.split(" ")[0]
            st.upstream = bool(rest)
            if "ahead " in rest:
                st.ahead = int(rest.split("ahead ")[1].split("]")[0].split(",")[0])
            if "behind " in rest:
                st.behind = int(rest.split("behind ")[1].split("]")[0])
        elif len(line) > 3:
            path = line[3:].strip('"')
            if " -> " in path:
                path = path.split(" -> ")[-1]
            st.changes.append((line[:2], path))
    remote = await run(["remote", "get-url", "origin"], root)
    st.remote = remote.out if remote.ok else ""
    count = await run(["rev-list", "--count", "HEAD"], root)
    st.commits = int(count.out) if count.ok and count.out.isdigit() else 0
    return st


async def init(folder: Path) -> Result:
    res = await run(["init", "-b", "main"], folder)
    if not res.ok:  # Git older than 2.28 has no -b
        res = await run(["init"], folder)
    ignore = folder / ".gitignore"
    if res.ok and not ignore.exists():
        ignore.write_text(GITIGNORE, encoding="utf-8")
    return res


async def commit_all(root: Path, message: str) -> Result:
    added = await run(["add", "-A"], root)
    if not added.ok:
        return added
    return await run(["commit", "-m", message], root)


async def push(root: Path, st: Status) -> Result:
    if st.upstream:
        return await run(["push"], root)
    return await run(["push", "-u", "origin", "HEAD"], root)


async def pull(root: Path) -> Result:
    return await run(["pull", "--ff-only"], root)


async def set_remote(root: Path, url: str, has_remote: bool) -> Result:
    return await run(["remote", "set-url" if has_remote else "add", "origin", url], root)


async def set_identity(root: Path, name: str, email: str) -> Result:
    res = await run(["config", "--global", "user.name", name], root)
    if res.ok:
        res = await run(["config", "--global", "user.email", email], root)
    return res


def needs_identity(res: Result) -> bool:
    return "tell me who you are" in res.out or "user.email" in res.out and not res.ok


@dataclass
class Version:
    sha: str
    when: str  # "2 days ago"
    message: str
    path: str  # the file's path in that commit, relative to the repository root


async def file_history(root: Path, file: Path, limit: int = 60) -> list[Version]:
    """Commits that changed this file, newest first (follows renames)."""
    # run beside the file so no path arithmetic is needed; --name-only paths are root-relative
    res = await run(
        ["log", "--follow", f"-n{limit}", "--name-only", "--format=%x00%h%x1f%ar%x1f%s", "--", file.name],
        file.parent,
    )
    rel = file.name
    if not res.ok:
        return []
    versions = []
    for block in res.out.split("\x00")[1:]:
        lines = [line for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        sha, when, message = (lines[0].split("\x1f") + ["", ""])[:3]
        versions.append(Version(sha, when, message, lines[1] if len(lines) > 1 else rel))
    return versions


async def file_at(root: Path, version: Version) -> str | None:
    res = await run(["show", f"{version.sha}:{version.path}"], root, strip=False)
    return res.out.replace("\r\n", "\n") if res.ok else None


async def head_text(file: Path) -> str | None:
    """The file as it is in the last commit, or None (new file, no commits, not a repository)."""
    res = await run(["show", f"HEAD:./{file.name}"], file.parent, strip=False)
    return res.out.replace("\r\n", "\n") if res.ok else None
