# SPDX-License-Identifier: AGPL-3.0-only
"""A best-effort lock on the data folder, so the running server and operator commands don't change players' progress
at the same time.

The server (`run_server.py serve`) holds this lock for as long as it runs. An operator command that writes to the same
`progress.json` by hand (`run_server.py gift`) checks it first: a running server keeps progress in memory and would
overwrite a change made straight to the file. The lock is advisory and released by the operating system when the process
ends (also on a crash), so a stale lock never blocks a later start.

Where locking isn't available, the calls say "don't know" rather than fail: nothing here is allowed to stop the server.
"""
from __future__ import annotations

import os

LOCK_NAME = "server.lock"

try:                                             # POSIX
    import fcntl

    def _grab(fh) -> bool:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _drop(fh) -> None:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
    _HAVE = True
except ImportError:                              # Windows
    try:
        import msvcrt

        def _grab(fh) -> bool:
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                return False

        def _drop(fh) -> None:
            try:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        _HAVE = True
    except ImportError:                          # no file locking on this platform
        _HAVE = False


def _path(data_dir) -> str:
    return os.path.join(str(data_dir), LOCK_NAME)


def _open(data_dir):
    return open(_path(data_dir), "a+")


def hold(data_dir):
    """Take the data folder's lock for this process. Returns the open file to keep (don't close it until the process is
    done), or None when the lock is already held by another process or locking isn't available. Never raises."""
    if not _HAVE:
        return None
    try:
        fh = _open(data_dir)
    except OSError:
        return None
    if _grab(fh):
        return fh
    fh.close()
    return None


def busy(data_dir):
    """True when another live process holds the lock, False when it's free, None when it can't be told (no locking
    here, or the folder can't be opened). Never raises."""
    if not _HAVE:
        return None
    try:
        fh = _open(data_dir)
    except OSError:
        return None
    try:
        if _grab(fh):
            _drop(fh)
            return False
        return True
    finally:
        fh.close()
