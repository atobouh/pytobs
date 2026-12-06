"""Suggest values for a keyword argument by reading how the installed library uses it.

`Panel.fit(..., box=` → the library's own code passes `box=box.ROUNDED`, `box=box.HEAVY`, …
so those are offered, with the import they need (`from rich import box`). `border_style=` →
`"red"`, `"bold blue"`, … as written in the library. Everything comes from the files on disk,
so it always matches the version you installed. No internet, no guessing.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

MAX_FILES = 2500
MAX_VALUE = 48
SKIP_DIRS = {"__pycache__", "node_modules", ".git"}

_memory: dict[str, dict[str, Any]] = {}


def package_root(module_path: Path) -> Path:
    """The top package folder a module belongs to (or the module file itself)."""
    folder = module_path.parent
    if not (folder / "__init__.py").exists():
        return module_path
    while (folder.parent / "__init__.py").exists():
        folder = folder.parent
    return folder


def _module_name(file: Path, root: Path) -> str:
    if root.is_file():
        return root.stem
    rel = file.relative_to(root.parent).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _resolve(module: str, level: int, here: str, is_package: bool) -> str:
    if not level:
        return module
    base = here.split(".")
    if not is_package:
        base = base[:-1]
    if level > 1:
        base = base[: len(base) - (level - 1)]
    return ".".join([*base, module] if module else base)


def _exists(dotted: str, root: Path) -> Path | None:
    """The file of module `dotted` inside this package, if it is one."""
    if root.is_file():
        return None
    parts = dotted.split(".")
    if parts[0] != root.name:
        return None
    path = root.parent.joinpath(*parts)
    if (path / "__init__.py").exists():
        return path / "__init__.py"
    if path.with_suffix(".py").exists():
        return path.with_suffix(".py")
    return None


def _constants(file: Path) -> list[str]:
    """Top-level CAPITAL names in a module, e.g. ROUNDED, HEAVY, DOUBLE in rich.box."""
    try:
        tree = ast.parse(file.read_text(encoding="utf-8", errors="replace"))
    except (OSError, SyntaxError, ValueError):
        return []
    names = []
    for node in tree.body:
        targets = (
            node.targets
            if isinstance(node, ast.Assign)
            else [node.target]
            if isinstance(node, ast.AnnAssign)
            else []
        )
        for t in targets:
            if isinstance(t, ast.Name) and t.id.isupper() and not t.id.startswith("_"):
                names.append(t.id)
    return names


def build_index(root: Path) -> dict[str, Any]:
    """keyword -> value text -> {count, funcs, import}; plus constants of modules used as values."""
    files: list[Path] = []
    if root.is_file():
        files = [root]
    else:
        for folder, dirs, names in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            files.extend(Path(folder) / n for n in names if n.endswith(".py"))
            if len(files) > MAX_FILES:
                break
    kws: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    modules: dict[str, list[str]] = {}
    for file in files[:MAX_FILES]:
        try:
            tree = ast.parse(file.read_text(encoding="utf-8", errors="replace"))
        except (OSError, SyntaxError, ValueError):
            continue
        here = _module_name(file, root)
        is_package = file.name == "__init__.py"
        imports: dict[str, str] = {}  # local name -> import statement a user can copy
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                source = _resolve(node.module or "", node.level, here, is_package)
                for alias in node.names:
                    if alias.name != "*" and source:
                        stmt = f"from {source} import {alias.name}"
                        imports[alias.asname or alias.name] = stmt
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname is None and "." not in alias.name:
                        imports[alias.name] = f"import {alias.name}"
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            fname = (
                func.attr
                if isinstance(func, ast.Attribute)
                else func.id
                if isinstance(func, ast.Name)
                else ""
            )
            for kw in node.keywords:
                if kw.arg is None:
                    continue
                value = kw.value
                stmt = None
                if isinstance(value, ast.Constant) and isinstance(
                    value.value, (str, int, float, bool, type(None))
                ):
                    if isinstance(value.value, str) and ("\n" in value.value or not value.value.strip()):
                        continue
                elif isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name):
                    stmt = imports.get(value.value.id)
                    if stmt is None:
                        continue  # self.x, a local variable: not something to copy
                    full = _full_module(stmt)
                    if full and full not in modules and (mod := _exists(full, root)) is not None:
                        modules[full] = _constants(mod)
                elif isinstance(value, ast.Name) and value.id in imports and value.id[:1].isupper():
                    stmt = imports[value.id]
                    m = re.match(r"from (\S+)\.(\w+) import (\w+)$", stmt)
                    if m and value.id.isupper():  # `from .box import ROUNDED` -> box.ROUNDED
                        stmt = f"from {m.group(1)} import {m.group(2)}"
                        value = ast.Attribute(ast.Name(m.group(2)), value.id)
                        full = f"{m.group(1)}.{m.group(2)}"
                        if full not in modules and (mod := _exists(full, root)) is not None:
                            modules[full] = _constants(mod)
                else:
                    continue
                if isinstance(value, ast.Constant) and value.value is None:
                    continue
                text = ast.unparse(value)
                if text.startswith("'") and '"' not in text:
                    text = '"' + text[1:-1] + '"'  # show strings the way most beginners write them
                if len(text) > MAX_VALUE:
                    continue
                entry = kws[kw.arg].setdefault(text, {"count": 0, "funcs": [], "import": stmt})
                entry["count"] += 1
                if fname and fname not in entry["funcs"] and len(entry["funcs"]) < 8:
                    entry["funcs"].append(fname)
    return {"kws": kws, "modules": modules}


def _full_module(stmt: str) -> str | None:
    """`from rich import box` -> rich.box; `import json` -> json."""
    m = re.match(r"from (\S+) import (\w+)$", stmt)
    if m:
        return f"{m.group(1)}.{m.group(2)}"
    m = re.match(r"import (\w+)$", stmt)
    return m.group(1) if m else None


def _stamp(root: Path) -> str:
    target = root if root.is_file() else root / "__init__.py"
    try:
        st = target.stat()
        return f"{st.st_mtime_ns}-{st.st_size}"
    except OSError:
        return "0"


def index_for(root: Path, cache_dir: str | None) -> dict[str, Any]:
    key = str(root)
    stamp = _stamp(root)
    cached = _memory.get(key)
    if cached and cached.get("stamp") == stamp:
        return cached
    path = None
    if cache_dir:
        name = hashlib.sha1(key.encode()).hexdigest()[:16] + ".json"
        path = Path(cache_dir) / name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("stamp") == stamp:
                _memory[key] = data
                return data
        except (OSError, ValueError):
            pass
    data = build_index(root)
    data["stamp"] = stamp
    _memory[key] = data
    if path is not None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass
    return data


LITERAL_RE = re.compile(r"Literal\[([^\]]*)\]")


def literal_values(annotation: str) -> list[str]:
    out = []
    for group in LITERAL_RE.findall(annotation or ""):
        out.extend(
            m.group(0) for m in re.finditer(r"'[^']*'|\"[^\"]*\"|-?\d+(?:\.\d+)?|True|False|None", group)
        )
    return [v.replace("'", '"') if v.startswith("'") else v for v in out]


def param_doc(docstring: str, name: str) -> str:
    """The lines that describe one parameter in a Google/NumPy/Sphinx docstring."""
    lines = docstring.splitlines()
    pattern = re.compile(rf"^\s*(?::param\s+)?\*{{0,2}}{re.escape(name)}\b\s*(\(|:|$)")
    for i, line in enumerate(lines):
        if pattern.match(line):
            indent = len(line) - len(line.lstrip())
            out = [line.strip()]
            for nxt in lines[i + 1 : i + 6]:
                if not nxt.strip() or len(nxt) - len(nxt.lstrip()) <= indent:
                    break
                out.append(nxt.strip())
            return " ".join(out)
    return ""


def suggest(
    kw: str,
    func: str,
    module_path: str | None,
    annotation: str,
    default: str | None,
    cache_dir: str | None,
) -> list[dict[str, Any]]:
    """Values for `kw`, best first: the function's own Literal choices, then what the library
    passes to this same function, then to any function, then sibling constants of a module."""
    items: dict[str, dict[str, Any]] = {}

    def add(text: str, note: str, rank: float, stmt: str | None = None) -> None:
        if text in items:
            if rank > items[text]["rank"]:
                items[text].update(rank=rank, note=note)
            return
        items[text] = {"name": text, "kind": "=", "note": note, "rank": rank, "import": stmt}

    for v in literal_values(annotation):
        add(v, "allowed value", 1000)
    if module_path:
        root = package_root(Path(module_path))
        data = index_for(root, cache_dir)
        seen = data["kws"].get(kw, {})
        pkg = root.stem if root.is_file() else root.name
        for text, entry in seen.items():
            same = func in entry["funcs"]
            uses = entry["count"]
            note = f"used {uses}× in {pkg}" + (f" · {func}()" if same else "")
            themed = text.startswith('"') and "." in text  # rich theme names like "scope.border"
            add(text, note, (500 if same else 100) + uses - (60 if themed else 0), entry["import"])
            full = _full_module(entry["import"]) if entry["import"] else None
            if full and "." in text and full in data["modules"]:
                base = text.split(".")[0]
                for const in data["modules"][full]:
                    add(f"{base}.{const}", f"also in {full}", 10, entry["import"])
    if default not in (None, "", "None") and len(default) <= MAX_VALUE:
        twin = next((t for t in items if t.endswith("." + default)), None)
        if twin:  # default `ROUNDED` is `box.ROUNDED` from your file's point of view
            items[twin]["note"] = "default · " + items[twin]["note"]
            items[twin]["rank"] += 2000
        elif default not in items:
            add(default, "default", 50)
        else:
            items[default]["note"] = "default · " + items[default]["note"]
    return sorted(items.values(), key=lambda i: -i["rank"])[:60]


def has_import(source: str, stmt: str) -> bool:
    """Is `from rich import box` (or an import giving the same name) already in the file?"""
    m = re.match(r"from (\S+) import (\w+)$", stmt)
    if m:
        pattern = rf"^\s*from {re.escape(m.group(1))} import [^\n]*\b{m.group(2)}\b"
    else:
        pattern = rf"^\s*{re.escape(stmt)}\b"
    return re.search(pattern, source, re.MULTILINE) is not None
