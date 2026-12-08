"""One-time Windows integration, run with `pypraxis --setup`.

Everything is per-user (no admin rights) and reversible with `pypraxis --uninstall`:
  1. installs the IBM Plex Mono font (regular, italic, bold) for the current user
  2. adds a "pypraxis" profile and one colour scheme per theme to Windows Terminal (a JSON fragment)
  3. adds "Edit with pypraxis" to the right-click menu for .py files
  4. adds a pypraxis shortcut to the Start menu
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

FONT_NAME = "IBM Plex Mono"
# file -> name Windows lists it under
FONTS = {
    "IBMPlexMono-Regular.ttf": "IBM Plex Mono (TrueType)",
    "IBMPlexMono-Italic.ttf": "IBM Plex Mono Italic (TrueType)",
    "IBMPlexMono-Bold.ttf": "IBM Plex Mono Bold (TrueType)",
    "IBMPlexMono-BoldItalic.ttf": "IBM Plex Mono Bold Italic (TrueType)",
}
OLD_FONT_REG_NAMES = ["Geist Mono (TrueType)"]  # what older versions installed
PROFILE_GUID = "{5b0f6a4e-3c1d-4f8e-9a2b-7d1e0c6f9a31}"


def scheme_name(theme: str) -> str:
    return f"pypraxis {theme}"


MENU_KEY = r"Software\Classes\SystemFileAssociations\.py\shell\pypraxis"


def _local() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")


def _fragment_path() -> Path:
    return _local() / "Microsoft" / "Windows Terminal" / "Fragments" / "pypraxis" / "pypraxis.json"


def _font_dir() -> Path:
    return _local() / "Microsoft" / "Windows" / "Fonts"


def _start_menu_link() -> Path:
    appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "pypraxis.lnk"


def _exe() -> str:
    """Quoted command for the installed launcher (pypraxis.exe from uv/pipx), or python -m pypraxis."""
    found = shutil.which("pypraxis")
    if found:
        return f'"{found}"'
    return f'"{sys.executable}" -m pypraxis'


def _wt() -> str | None:
    return shutil.which("wt") or shutil.which("wt.exe")


def _scheme(theme: str) -> dict:
    """A Windows Terminal colour scheme built from a pypraxis theme."""
    from .theme import PALETTES, is_dark, mix

    p = PALETTES[theme]
    dark = is_dark(theme)
    return {
        "name": scheme_name(theme),
        "background": p["base"],
        "foreground": p["text"],
        "cursorColor": p["accent"],
        "selectionBackground": p["overlay"],
        "black": p["surface"] if dark else p["text"],
        "red": p["error"],
        "green": p["ok"],
        "yellow": p["warn"],
        "blue": p["callable"],
        "purple": p["keyword"],
        "cyan": p["accent"],
        "white": p["muted"] if dark else p["overlay"],
        "brightBlack": p["faint"] if dark else p["muted"],
        "brightRed": mix(p["error"], p["text"], 0.2),
        "brightGreen": mix(p["ok"], p["text"], 0.2),
        "brightYellow": mix(p["warn"], p["text"], 0.2),
        "brightBlue": mix(p["callable"], p["text"], 0.2),
        "brightPurple": mix(p["keyword"], p["text"], 0.2),
        "brightCyan": mix(p["accent"], p["text"], 0.2),
        "brightWhite": p["text"] if dark else p["base"],
    }


def fragment(theme: str, font_ok: bool) -> dict:
    from .theme import PALETTES

    return {"profiles": [_profile(theme, font_ok)], "schemes": [_scheme(t) for t in PALETTES]}


def sync_theme(theme: str) -> None:
    """Point the Windows Terminal profile at the theme chosen inside pypraxis (next window)."""
    path = _fragment_path()
    if sys.platform != "win32" or not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        font_ok = FONT_NAME in json.dumps(data.get("profiles", []))
        path.write_text(json.dumps(fragment(theme, font_ok), indent=2), encoding="utf-8")
    except (OSError, ValueError):
        pass


def _profile(theme: str, font_ok: bool) -> dict:
    from .theme import PALETTES

    return {
        "guid": PROFILE_GUID,
        "name": "pypraxis",
        "commandline": _exe(),
        "startingDirectory": "%USERPROFILE%",
        "colorScheme": scheme_name(theme),
        "font": {
            "face": f"{FONT_NAME}, Cascadia Mono" if font_ok else "Cascadia Mono",
            "size": 11,
            "weight": "normal",
            "cellHeight": "1.3",
        },
        "padding": "18, 14, 18, 10",
        "cursorShape": "bar",
        "antialiasingMode": "grayscale",
        "scrollbarState": "hidden",
        "suppressApplicationTitle": True,
        "tabTitle": "pypraxis",
        "tabColor": PALETTES[theme]["base"],
        "opacity": 88,  # with the glass effect on, the editor shows the blurred desktop
        "useAcrylic": True,
        "hidden": False,
    }


def _install_font() -> bool:
    import winreg  # type: ignore[import-not-found]

    folder = _font_dir()
    folder.mkdir(parents=True, exist_ok=True)
    key = r"Software\Microsoft\Windows NT\CurrentVersion\Fonts"
    added = []
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        for file, reg_name in FONTS.items():
            dest = folder / file
            if not dest.exists():
                shutil.copyfile(Path(__file__).parent / "assets" / "fonts" / file, dest)
            winreg.SetValueEx(k, reg_name, 0, winreg.REG_SZ, str(dest))
            added.append(dest)
    try:  # make the font available to running apps without a sign-out
        import ctypes

        for dest in added:
            ctypes.windll.gdi32.AddFontResourceW(str(dest))  # type: ignore[attr-defined]
        HWND_BROADCAST, WM_FONTCHANGE = 0xFFFF, 0x001D
        ctypes.windll.user32.SendMessageTimeoutW(  # type: ignore[attr-defined]
            HWND_BROADCAST, WM_FONTCHANGE, 0, 0, 0x0002, 1000, None
        )
    except Exception:
        pass
    return True


def _install_menu() -> None:
    import winreg  # type: ignore[import-not-found]

    wt = _wt()
    exe_cmd = _exe()
    command = f'"{wt}" -p "pypraxis" {exe_cmd} "%1"' if wt else f'{exe_cmd} "%1"'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, MENU_KEY) as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "Edit with pypraxis")
        icon = shutil.which("pypraxis")
        if icon:
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, icon)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, MENU_KEY + r"\command") as k:
        winreg.SetValueEx(k, "", 0, winreg.REG_SZ, command)


def _install_shortcut() -> None:
    wt = _wt()
    link = _start_menu_link()
    link.parent.mkdir(parents=True, exist_ok=True)
    target, arguments = (wt, '-p "pypraxis"') if wt else (shutil.which("pypraxis") or sys.executable, "")
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:PYPRAXIS_LNK);"
        "$s.TargetPath=$env:PYPRAXIS_TARGET;$s.Arguments=$env:PYPRAXIS_ARGS;"
        "$s.Description='pypraxis - write, run, fix';$s.Save()"
    )
    env = dict(os.environ, PYPRAXIS_LNK=str(link), PYPRAXIS_TARGET=target or "", PYPRAXIS_ARGS=arguments)
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
        env=env,
        capture_output=True,
        check=False,
    )


def setup() -> int:
    if sys.platform != "win32":
        print("pypraxis --setup is for Windows. On other systems just run: pypraxis")
        return 0
    steps = []
    try:
        font_ok = _install_font()
        steps.append(f"font        {FONT_NAME} installed for your user")
    except Exception as exc:
        font_ok = False
        steps.append(f"font        skipped ({exc}); using Cascadia Mono")
    from .paths import Session
    from .theme import DEFAULT_THEME, PALETTES

    theme = Session.load().theme or DEFAULT_THEME
    theme = theme if theme in PALETTES else DEFAULT_THEME
    path = _fragment_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fragment(theme, font_ok), indent=2), encoding="utf-8")
    steps.append("terminal    'pypraxis' profile added to Windows Terminal")
    try:
        _install_menu()
        steps.append("explorer    right-click a .py file > 'Edit with pypraxis'")
    except Exception as exc:
        steps.append(f"explorer    skipped ({exc})")
    try:
        _install_shortcut()
        steps.append("start menu  'pypraxis' shortcut added")
    except Exception as exc:
        steps.append(f"start menu  skipped ({exc})")
    print("\n  pypraxis is set up\n")
    for s in steps:
        print("  " + s)
    print("\n  Restart Windows Terminal, then pick 'pypraxis' from the tab menu,")
    print("  or run `pypraxis file.py` in any terminal.\n")
    if not _wt():
        print("  Windows Terminal was not found. Install it from the Microsoft Store for the full look.\n")
    return 0


def uninstall() -> int:
    if sys.platform != "win32":
        return 0
    import winreg  # type: ignore[import-not-found]

    path = _fragment_path()
    if path.exists():
        path.unlink()
        try:
            path.parent.rmdir()
        except OSError:
            pass
    for key in (MENU_KEY + r"\command", MENU_KEY):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except OSError:
            pass
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows NT\CurrentVersion\Fonts",
            0,
            winreg.KEY_SET_VALUE,
        ) as k:
            for reg_name in [*FONTS.values(), *OLD_FONT_REG_NAMES]:
                try:
                    winreg.DeleteValue(k, reg_name)
                except OSError:
                    pass
    except OSError:
        pass
    link = _start_menu_link()
    if link.exists():
        link.unlink()
    print("pypraxis integration removed. The font file stays until you sign out;")
    print(f"delete it from {_font_dir()} if you like. Remove the app with: uv tool uninstall pypraxis")
    return 0
