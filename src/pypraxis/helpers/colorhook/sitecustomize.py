"""Loaded at start-up of programs pypraxis runs (it is put first on PYTHONPATH).

pypraxis's output pane understands colour codes, but on Windows a program's output goes
through a pipe, and rich then takes its old-console path, which drops every colour.
This tells rich, when (and only if) the program imports it, that the console is modern.
"""

import sys

if sys.platform == "win32":
    import importlib.abc
    import importlib.machinery

    class _RichColour(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path, target=None):
            if name != "rich.console":
                return None
            sys.meta_path.remove(self)
            spec = importlib.machinery.PathFinder.find_spec(name, path)
            if spec is None or spec.loader is None:
                return spec
            load = spec.loader.exec_module

            def exec_module(module):
                load(module)
                module.detect_legacy_windows = lambda: False

            spec.loader.exec_module = exec_module
            return spec

    sys.meta_path.insert(0, _RichColour())
