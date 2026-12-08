import json

from pypraxis import winsetup


def test_fragment_is_valid_terminal_json() -> None:
    from pypraxis.theme import PALETTES

    data = json.loads(json.dumps(winsetup.fragment("Paper", True)))
    profile = data["profiles"][0]
    assert profile["colorScheme"] == "pypraxis Paper"
    assert {s["name"] for s in data["schemes"]} == {f"pypraxis {t}" for t in PALETTES}
    assert profile["font"]["face"].startswith("IBM Plex Mono")
    assert profile["commandline"].startswith('"')  # quoted: user paths can contain spaces
    for scheme in data["schemes"]:
        for key in ("background", "foreground", "black", "brightWhite", "cursorColor", "brightRed"):
            assert scheme[key].startswith("#") and len(scheme[key]) == 7


def test_fonts_are_bundled() -> None:
    from pathlib import Path

    for file in winsetup.FONTS:
        font = Path(winsetup.__file__).parent / "assets" / "fonts" / file
        assert font.exists() and font.stat().st_size > 100_000


def test_setup_is_a_no_op_off_windows(capsys) -> None:
    import sys

    if sys.platform != "win32":
        assert winsetup.setup() == 0
        assert "for Windows" in capsys.readouterr().out
