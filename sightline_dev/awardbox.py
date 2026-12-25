# SPDX-License-Identifier: AGPL-3.0-only
"""Finished matches that couldn't be saved yet.

A regional server sends a match's XP, GP, challenges and records to the main server, which keeps them. While the main
server was restarting or out of reach, the match was dropped ("match not counted"). Now it is written into a folder of the
data directory first and leaves it once the main server has it; what is still there is sent again every RETRY_SECONDS, also
after a restart of this server.

Each entry has a number of its own ("mid"), kept with the account on the main server (first_time), so an entry sent twice
(the main server had it, its answer got lost) counts once.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid

from . import datadir

RETRY_SECONDS = 20.0
IN_FLIGHT_SECONDS = 60.0          # an entry this young may still be on its way: left to the one who wrote it
KEEP_SECONDS = 2 * 86400.0        # given up after two days
KEEP_FILES = 5000
SEEN_KEPT = 12                    # numbers kept with an account
MID = re.compile(r"\A[0-9a-f]{32}\Z")

_lock = threading.Lock()
_tries: dict = {}                 # number -> how often it failed (the ones that never failed go first)


def folder() -> str:
    return datadir.path("awards_waiting")


def new_id() -> str:
    return uuid.uuid4().hex


def _file(mid: str) -> str:
    return os.path.join(folder(), mid + ".json")


def keep(entry: dict, mid: str | None = None, now: float | None = None) -> str | None:
    """Write an entry down; its number, or None when it couldn't be written (it is then only sent once, as before)."""
    mid = mid or new_id()
    try:
        os.makedirs(folder(), exist_ok=True)
        with _lock:
            if len(os.listdir(folder())) >= KEEP_FILES:
                return None
            tmp = _file(mid) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(dict(entry, mid=mid, t=time.time() if now is None else now), fh, separators=(",", ":"))
            os.replace(tmp, _file(mid))
        return mid
    except (OSError, TypeError, ValueError):
        return None


def done(mid: str | None) -> None:
    if not mid or not MID.match(str(mid)):
        return
    _tries.pop(mid, None)
    try:
        os.remove(_file(mid))
    except OSError:
        pass


def waiting(now: float | None = None, older: float = IN_FLIGHT_SECONDS) -> list[dict]:
    """The entries to send again, the oldest first (one that failed before goes behind the others). One that can't be read or is older than two days goes."""
    now = time.time() if now is None else now
    out = []
    try:
        names = os.listdir(folder())
    except OSError:
        return []
    for name in names:
        mid, ext = os.path.splitext(name)
        if ext != ".json" or not MID.match(mid):
            continue
        try:
            with open(_file(mid), encoding="utf-8") as fh:
                e = json.load(fh)
            t = float(e["t"])
        except OSError:
            continue
        except (ValueError, KeyError, TypeError):
            done(mid)
            continue
        if now - t > KEEP_SECONDS:
            done(mid)
        elif now - t >= older:
            out.append(dict(e, mid=mid, t=t))
    return sorted(out, key=lambda e: (_tries.get(e["mid"], 0), e["t"]))


def failed(mid: str) -> int:
    """It didn't go through this time; how often that is now."""
    _tries[mid] = _tries.get(mid, 0) + 1
    return _tries[mid]


def first_time(kept: dict, mid, top: int = SEEN_KEPT) -> bool:
    """(main server) Is this number new here? kept: the account's or clan's own record, saved with the change."""
    if not isinstance(mid, str) or not MID.match(mid):
        return True                    # from a server without numbers
    seen = kept.setdefault("mids", [])
    if mid in seen:
        return False
    seen.append(mid)
    del seen[:-top]
    return True
