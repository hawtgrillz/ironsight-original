# SPDX-License-Identifier: AGPL-3.0-only
"""Is this the launcher's own Python?

Python loads this file by itself at every start of the launcher's programs, so loading it does one small thing and can't
fail. The launcher asks require_reviewed_runtime() before it hands a player's sign-in to a program: it must be the Python
and the packages that came with the launcher, not some other one of the PC.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE in sys.path:
    sys.path.remove(HERE)
sys.path.insert(0, HERE)                     # this launcher's modules before any others of the same name

NOTE = "launcher-runtime.json"                # in runtime/, written by the build: which Python and packages were packed
PACKAGES = {"cryptography", "cffi", "pycparser"}
MODULES = ("cryptography", "cffi", "_cffi_backend", "pycparser")


def require_reviewed_runtime() -> None:
    """RuntimeError unless everything is as it was packed."""
    import importlib
    import importlib.metadata
    import json
    import platform
    import struct

    def need(good, what: str) -> None:
        if not good:
            raise RuntimeError("this isn't the launcher's own Python: " + what)

    need(sys.platform == "win32" and sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 13)
         and struct.calcsize("P") == 8, "another version")
    runtime = os.path.dirname(os.path.abspath(sys.executable))
    need(os.path.normcase(runtime) == os.path.normcase(os.path.join(os.path.dirname(HERE), "runtime")), "another folder")
    packages = os.path.join(runtime, "Lib", "site-packages")
    note = os.path.join(runtime, NOTE)
    _no_links(need, note, runtime)
    try:
        with open(note, encoding="utf-8-sig") as fh:
            said = json.load(fh)
    except (OSError, ValueError):
        said = None
    need(isinstance(said, dict) and set(said) == {"python", "packages"} and isinstance(said["packages"], dict)
         and set(said["packages"]) == PACKAGES, "its note is missing or wrong")
    need(platform.python_version() == said["python"], "another version than the one that was packed")
    for name in MODULES:
        try:
            place = importlib.import_module(name).__file__
        except ImportError:
            place = None
        need(place and _inside(place, packages), f"{name} is missing or from another place")
        _no_links(need, place, runtime)
    for name, version in said["packages"].items():
        found = [d.version for d in importlib.metadata.distributions(name=name, path=[packages])]
        need(found == [version], f"{name} is of another version")


def _inside(path: str, folder: str) -> bool:
    path, folder = (os.path.normcase(os.path.abspath(p)) for p in (path, folder))
    return path.startswith(folder + os.sep)


def _no_links(need, path: str, top: str) -> None:
    """No link or junction from the file up to the package's folder."""
    path, last = os.path.abspath(path), os.path.dirname(os.path.abspath(top))
    while True:
        need(not os.path.islink(path) and not os.path.isjunction(path), "a link leads out of it")
        up = os.path.dirname(path)
        if os.path.normcase(path) == os.path.normcase(last) or up == path:
            return
        path = up
