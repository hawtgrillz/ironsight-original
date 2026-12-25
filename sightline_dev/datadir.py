# SPDX-License-Identifier: AGPL-3.0-only
"""Where the server's data is: accounts, progress, settings. The folder "data" beside the server's own one.

The tests never use it (Dec 23: run in a server's folder they changed players' accounts and left a settings file with one
line in it). Whatever starts them, this is the one place that knows: they get an empty folder of their own, which goes when
they are done, and the programs they start get the same one. Anything that still tries to write into the real one is
stopped there, and the run ends with an error, even when the code around it swallowed that.
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REAL = os.path.normpath(os.path.join(HERE, "..", "..", "data"))
TEST_VARIABLE = "IRONSIGHT_TEST_DATA"          # "<this folder><separator><the tests' folder>": for this copy of the server only


def _tests_run() -> bool:
    """Is this process a test run? Said by what was started, never by which modules are loaded: a server is run_server.py."""
    if "pytest" in sys.modules or "_pytest" in sys.modules:
        return True
    main = os.path.abspath(getattr(sys.modules.get("__main__"), "__file__", None) or os.sep)
    folder, name = os.path.split(main)
    if name == "run_server.py":
        return False
    return (os.path.basename(folder) in ("unittest", "tests") or name.startswith("test_")
            or name.startswith("pytest") or "pytest" in folder.split(os.sep))


class RealDataTouched(AssertionError):
    """A test tried to change the server's own data."""


_touched: list = []
_WRITES = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
# audit events (Python's sys.addaudithook) that change the paths among their arguments
_CHANGES = frozenset({"os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.truncate", "os.link", "os.symlink", "os.chmod",
                      "os.utime", "sqlite3.connect", "shutil.rmtree", "shutil.move", "shutil.copyfile", "shutil.copytree"})


def _inside(path) -> bool:
    try:
        path = os.path.abspath(os.fsdecode(path))
    except (TypeError, ValueError):
        return False                           # a file number, a connection to memory
    for real in {REAL, os.path.realpath(REAL)}:
        if os.path.normcase(path) == os.path.normcase(real) or os.path.normcase(path).startswith(os.path.normcase(real) + os.sep):
            return True
    return False


def _guard(event: str, args: tuple) -> None:
    if event == "open":
        path, mode, flags = args
        if not (isinstance(mode, str) and set(mode) & set("wax+")) and not (flags or 0) & _WRITES:
            return
        paths = (path,)
    elif event == "shutil.copyfile" or event == "shutil.copytree":
        paths = args[1:2]                      # reading from it is no harm
    elif event in _CHANGES:
        paths = args
    else:
        return
    for path in paths:
        if isinstance(path, (str, bytes, os.PathLike)) and _inside(path):
            _touched.append((event, os.fsdecode(path)))
            raise RealDataTouched(f"a test tried to change the server's own data: {event} {os.fsdecode(path)}")


def _end() -> None:
    if _touched:
        sys.stdout.flush()
        # (in the words of a failed test: what reads the output for those finds it)
        print(f"\nERROR: the tests tried to change the server's own data ({len(_touched)} times; it was stopped)", file=sys.stderr)
        for event, path in _touched[:10]:
            print(f"  {event} {path}", file=sys.stderr)
        sys.stderr.flush()
        os._exit(99)


def _tests_folder() -> str | None:
    here, _, folder = os.environ.get(TEST_VARIABLE, "").partition(os.pathsep)
    if folder and os.path.normcase(here) == os.path.normcase(HERE):
        mine = folder                          # started by a test
    elif _tests_run():
        import atexit
        import shutil
        import tempfile
        mine = os.path.join(tempfile.mkdtemp(prefix="ironsight-tests-"), "data")
        os.mkdir(mine)
        os.environ[TEST_VARIABLE] = HERE + os.pathsep + mine
        atexit.register(_end)                  # (the last of the two to run)
        atexit.register(shutil.rmtree, os.path.dirname(mine), True)
    else:
        return None
    if _inside(mine):
        raise RealDataTouched(f"the tests' data folder is the server's own: {mine}")
    sys.addaudithook(_guard)
    return mine


TESTS = _tests_folder()
DATA = TESTS or REAL


def path(*names: str) -> str:
    return os.path.join(DATA, *names)
